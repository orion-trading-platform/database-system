package handlers

import (
	"bytes"
	"context"
	"crypto/rand"
	"crypto/sha256"
	_ "embed"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"strconv"
	"strings"
	"time"

	"github.com/golang-jwt/jwt/v5"
	"golang.org/x/crypto/argon2"

	"trading-platform-api-go/database"
	"trading-platform-api-go/models"
)

//go:embed emails/password_reset.html
var passwordResetTemplate string

//go:embed emails/welcome_upon_signup.html
var welcomeTemplate string

//go:embed emails/password_reset_confirmation.html
var passwordResetConfirmationTemplate string

//go:embed emails/user_deleted.html
var userDeletedTemplate string

// AuthHandler handles all /auth endpoints.
type AuthHandler struct {
	Rows               bigtableRows
	Tokens             TokenStore
	AccessSecret       []byte
	RefreshSecret      []byte
	AccessExpiry       time.Duration
	RefreshExpiry      time.Duration
	ResetExpiry        time.Duration
	ResendAPIKey       string
	ResetPasswordURL   string
	FromEmail          string
	RecaptchaSecretKey string
}

// Argon2id parameters — must match Python passlib defaults for cross-backend hash compatibility.
const (
	argon2Time    = 3
	argon2Memory  = 65536
	argon2Threads = 4
	argon2KeyLen  = 32
	argon2SaltLen = 16
)

// dummyHash is a valid Argon2id hash of "dummy_unused_password", used for timing-safe login.
// When the email is not found, we still run a full Argon2 comparison to prevent timing attacks.
var dummyHash = func() string {
	salt := make([]byte, argon2SaltLen)
	_, _ = io.ReadFull(rand.Reader, salt)
	hash := argon2.IDKey([]byte("dummy_unused_password"), salt, argon2Time, argon2Memory, argon2Threads, argon2KeyLen)
	return encodeArgon2Hash(salt, hash)
}()

// googleOAuthNoPassword is the sentinel stored as password_hash for Google OAuth users.
const googleOAuthNoPassword = "GOOGLE_OAUTH_NO_PASSWORD"

// Context key for authenticated user ID.
type ctxKey int

const userIDKey ctxKey = iota

// UserIDFromCtx retrieves the authenticated user ID set by RequireAuth.
func UserIDFromCtx(ctx context.Context) (string, bool) {
	v, ok := ctx.Value(userIDKey).(string)
	return v, ok
}

const svcAuthKey ctxKey = 1

// IsServiceAuth reports whether the request was authenticated via the service API key.
func IsServiceAuth(ctx context.Context) bool {
	v, _ := ctx.Value(svcAuthKey).(bool)
	return v
}

// RequireAuthOrServiceKey returns middleware that accepts either a valid Bearer JWT
// or an X-Service-Key header matching key.
func (h *AuthHandler) RequireAuthOrServiceKey(key string) func(http.Handler) http.Handler {
	return func(next http.Handler) http.Handler {
		return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			if key != "" && r.Header.Get("X-Service-Key") == key {
				ctx := context.WithValue(r.Context(), svcAuthKey, true)
				next.ServeHTTP(w, r.WithContext(ctx))
				return
			}
			h.RequireAuth(next).ServeHTTP(w, r)
		})
	}
}

// RequireServiceKey returns middleware that accepts only X-Service-Key matching key.
// If key is empty (misconfiguration), responds with 503.
func RequireServiceKey(key string) func(http.Handler) http.Handler {
	return func(next http.Handler) http.Handler {
		return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			if key == "" {
				writeError(w, http.StatusServiceUnavailable, "Service key not configured")
				return
			}
			if r.Header.Get("X-Service-Key") != key {
				writeError(w, http.StatusUnauthorized, "Invalid or missing service key")
				return
			}
			next.ServeHTTP(w, r)
		})
	}
}

// --- Argon2id helpers ---

func encodeArgon2Hash(salt, hash []byte) string {
	saltB64 := base64.RawStdEncoding.EncodeToString(salt)
	hashB64 := base64.RawStdEncoding.EncodeToString(hash)
	return fmt.Sprintf("$argon2id$v=19$m=%d,t=%d,p=%d$%s$%s",
		argon2Memory, argon2Time, argon2Threads, saltB64, hashB64)
}

func hashPassword(password string) (string, error) {
	salt := make([]byte, argon2SaltLen)
	if _, err := io.ReadFull(rand.Reader, salt); err != nil {
		return "", err
	}
	hash := argon2.IDKey([]byte(password), salt, argon2Time, argon2Memory, argon2Threads, argon2KeyLen)
	return encodeArgon2Hash(salt, hash), nil
}

func verifyPassword(password, encodedHash string) bool {
	// Format: $argon2id$v=19$m=65536,t=3,p=4$<salt_b64>$<hash_b64>
	parts := strings.Split(encodedHash, "$")
	if len(parts) != 6 || parts[1] != "argon2id" {
		return false
	}
	salt, err := base64.RawStdEncoding.DecodeString(parts[4])
	if err != nil {
		return false
	}
	expectedHash, err := base64.RawStdEncoding.DecodeString(parts[5])
	if err != nil {
		return false
	}
	// Parse parameters from parts[3]: "m=65536,t=3,p=4"
	var m, t uint32
	var p uint8
	fmt.Sscanf(parts[3], "m=%d,t=%d,p=%d", &m, &t, &p)

	computedHash := argon2.IDKey([]byte(password), salt, t, m, p, uint32(len(expectedHash)))
	// Constant-time comparison
	if len(computedHash) != len(expectedHash) {
		return false
	}
	var diff byte
	for i := range computedHash {
		diff |= computedHash[i] ^ expectedHash[i]
	}
	return diff == 0
}

func validatePassword(password string) bool {
	return len(password) >= 8 && len(password) <= 128
}

func normalizeEmail(email string) string {
	return strings.ToLower(strings.TrimSpace(email))
}

// --- JWT helpers ---

type authClaims struct {
	jwt.RegisteredClaims
	Type string `json:"type"`
	Ver  int64  `json:"ver"`
}

func (h *AuthHandler) mintAccessToken(userID string, ver int64) (string, error) {
	jti := randomHex(16)
	claims := authClaims{
		RegisteredClaims: jwt.RegisteredClaims{
			Subject:   userID,
			IssuedAt:  jwt.NewNumericDate(time.Now()),
			ExpiresAt: jwt.NewNumericDate(time.Now().Add(h.AccessExpiry)),
			ID:        jti,
		},
		Type: "access",
		Ver:  ver,
	}
	token := jwt.NewWithClaims(jwt.SigningMethodHS256, claims)
	return token.SignedString(h.AccessSecret)
}

func (h *AuthHandler) mintRefreshToken(ctx context.Context, userID string, ver int64) (string, error) {
	jti := randomHex(16)
	claims := authClaims{
		RegisteredClaims: jwt.RegisteredClaims{
			Subject:   userID,
			IssuedAt:  jwt.NewNumericDate(time.Now()),
			ExpiresAt: jwt.NewNumericDate(time.Now().Add(h.RefreshExpiry)),
			ID:        jti,
		},
		Type: "refresh",
		Ver:  ver,
	}
	token := jwt.NewWithClaims(jwt.SigningMethodHS256, claims)
	raw, err := token.SignedString(h.RefreshSecret)
	if err != nil {
		return "", err
	}
	// Store SHA256(raw) under rt:{jti} to allow revocation checks.
	key := fmt.Sprintf("rt:%s", jti)
	if err := h.Tokens.Set(ctx, key, sha256hex(raw), h.RefreshExpiry); err != nil {
		return "", err
	}
	return raw, nil
}

func (h *AuthHandler) parseAccessToken(raw string) (*authClaims, error) {
	token, err := jwt.ParseWithClaims(raw, &authClaims{}, func(t *jwt.Token) (interface{}, error) {
		if _, ok := t.Method.(*jwt.SigningMethodHMAC); !ok {
			return nil, fmt.Errorf("unexpected signing method")
		}
		return h.AccessSecret, nil
	})
	if err != nil {
		return nil, err
	}
	claims, ok := token.Claims.(*authClaims)
	if !ok || !token.Valid {
		return nil, fmt.Errorf("invalid token")
	}
	return claims, nil
}

func (h *AuthHandler) parseRefreshToken(raw string) (*authClaims, error) {
	token, err := jwt.ParseWithClaims(raw, &authClaims{}, func(t *jwt.Token) (interface{}, error) {
		if _, ok := t.Method.(*jwt.SigningMethodHMAC); !ok {
			return nil, fmt.Errorf("unexpected signing method")
		}
		return h.RefreshSecret, nil
	})
	if err != nil {
		return nil, err
	}
	claims, ok := token.Claims.(*authClaims)
	if !ok || !token.Valid {
		return nil, fmt.Errorf("invalid token")
	}
	return claims, nil
}

// --- Crypto helpers ---

func sha256hex(s string) string {
	h := sha256.Sum256([]byte(s))
	return fmt.Sprintf("%x", h)
}

func randomHex(n int) string {
	b := make([]byte, n)
	_, _ = rand.Read(b)
	return fmt.Sprintf("%x", b)
}

// --- Bigtable helpers ---

func (h *AuthHandler) lookupUserByEmail(ctx context.Context, email string) (string, map[string][]byte, error) {
	emailKey := fmt.Sprintf("user_email#%s", email)
	indexData, err := h.Rows.ReadRow(ctx, database.TableUsers, emailKey)
	if err != nil {
		return "", nil, err
	}
	if indexData == nil {
		return "", nil, nil
	}
	uid := database.DecodeString(indexData["user_id"])

	userKey := database.CreateRowKey("user", uid)
	userData, err := h.Rows.ReadRow(ctx, database.TableUsers, userKey)
	if err != nil {
		return "", nil, err
	}
	return uid, userData, nil
}


func (h *AuthHandler) createUser(ctx context.Context, email, passwordHash string) (string, error) {
	// Check uniqueness
	emailKey := fmt.Sprintf("user_email#%s", email)
	existing, err := h.Rows.ReadRow(ctx, database.TableUsers, emailKey)
	if err != nil {
		return "", err
	}
	if existing != nil {
		return "", fmt.Errorf("email already registered")
	}

	userID := strconv.FormatInt(time.Now().UnixMicro(), 10)
	userKey := database.CreateRowKey("user", userID)
	if err := h.Rows.WriteRow(ctx, database.TableUsers, userKey, map[string]interface{}{
		"email":         email,
		"password_hash": passwordHash,
		"created_at":    time.Now().UnixMicro(),
	}); err != nil {
		return "", err
	}
	if err := h.Rows.WriteRow(ctx, database.TableUsers, emailKey, map[string]interface{}{
		"user_id": userID,
	}); err != nil {
		return "", err
	}
	accountKey := database.CreateRowKey("account", userID)
	if err := h.Rows.WriteRow(ctx, database.TableAccounts, accountKey, map[string]interface{}{
		"user_id":  userID,
		"balance":  float64(0),
		"currency": "USD",
		"version":  int64(0),
	}); err != nil {
		return "", err
	}
	return userID, nil
}

func userReadFromData(uid string, data map[string][]byte) models.UserRead {
	createdAt := database.DecodeInt(data["created_at"])
	passwordHash := database.DecodeString(data["password_hash"])
	return models.UserRead{
		UserID:            uid,
		Email:             database.DecodeString(data["email"]),
		CreatedAt:         time.UnixMicro(createdAt).UTC().Format(time.RFC3339),
		HasPassword:       passwordHash != "" && passwordHash != googleOAuthNoPassword,
		ProfilePictureURL: database.DecodeString(data["profile_picture_url"]),
	}
}

// --- Middleware ---

// RequireAuth validates the Bearer access token and sets the user ID in context.
func (h *AuthHandler) RequireAuth(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		authHeader := r.Header.Get("Authorization")
		if !strings.HasPrefix(authHeader, "Bearer ") {
			writeError(w, http.StatusUnauthorized, "Missing or invalid Authorization header")
			return
		}
		raw := strings.TrimPrefix(authHeader, "Bearer ")
		claims, err := h.parseAccessToken(raw)
		if err != nil || claims.Type != "access" {
			writeError(w, http.StatusUnauthorized, "Invalid or expired access token")
			return
		}
		uid := claims.Subject
		if uid == "" {
			writeError(w, http.StatusUnauthorized, "Invalid token subject")
			return
		}
		if !h.checkVersion(r.Context(), uid, claims.Ver) {
			writeError(w, http.StatusUnauthorized, "Token invalidated")
			return
		}
		ctx := context.WithValue(r.Context(), userIDKey, uid)
		next.ServeHTTP(w, r.WithContext(ctx))
	})
}

// --- Endpoints ---

// Register handles POST /auth/register
func (h *AuthHandler) Register(w http.ResponseWriter, r *http.Request) {
	var req models.RegisterRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		writeError(w, http.StatusBadRequest, "Invalid request body")
		return
	}
	if err := verifyRecaptcha(h.RecaptchaSecretKey, req.RecaptchaToken); err != nil {
		writeError(w, http.StatusBadRequest, "reCAPTCHA verification failed")
		return
	}
	req.Email = normalizeEmail(req.Email)
	if req.Email == "" {
		writeError(w, http.StatusBadRequest, "Email is required")
		return
	}
	if !validatePassword(req.Password) {
		writeError(w, http.StatusBadRequest, "Password must be 8-128 characters")
		return
	}

	passwordHash, err := hashPassword(req.Password)
	if err != nil {
		writeError(w, http.StatusInternalServerError, "Failed to hash password")
		return
	}

	userID, err := h.createUser(r.Context(), req.Email, passwordHash)
	if err != nil {
		if err.Error() == "email already registered" {
			writeError(w, http.StatusConflict, "Email already registered")
			return
		}
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}
	_ = sendWelcomeEmail(h.ResendAPIKey, h.FromEmail, req.Email)

	writeJSON(w, http.StatusCreated, models.UserRead{
		UserID:    userID,
		Email:     req.Email,
		CreatedAt: time.Now().UTC().Format(time.RFC3339),
	})
}

// Login handles POST /auth/login
func (h *AuthHandler) Login(w http.ResponseWriter, r *http.Request) {
	var req models.LoginRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		writeError(w, http.StatusBadRequest, "Invalid request body")
		return
	}
	if err := verifyRecaptcha(h.RecaptchaSecretKey, req.RecaptchaToken); err != nil {
		writeError(w, http.StatusBadRequest, "reCAPTCHA verification failed")
		return
	}
	req.Email = normalizeEmail(req.Email)

	uid, userData, err := h.lookupUserByEmail(r.Context(), req.Email)
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}

	// Timing-safe: always run Argon2 verify regardless of whether user exists.
	hashToVerify := dummyHash
	if userData != nil {
		hashToVerify = database.DecodeString(userData["password_hash"])
	}
	if !verifyPassword(req.Password, hashToVerify) || userData == nil || hashToVerify == googleOAuthNoPassword {
		writeError(w, http.StatusUnauthorized, "Invalid email or password")
		return
	}

	pair, err := h.mintTokenPair(r.Context(), uid)
	if err != nil {
		writeError(w, http.StatusInternalServerError, "Failed to issue tokens")
		return
	}
	writeJSON(w, http.StatusOK, pair)
}

// LoginGoogle handles POST /auth/login/google
func (h *AuthHandler) LoginGoogle(w http.ResponseWriter, r *http.Request) {
	var req models.GoogleLoginRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		writeError(w, http.StatusBadRequest, "Invalid request body")
		return
	}

	email, pictureURL, err := fetchGoogleInfo(req.GoogleAccessToken)
	if err != nil {
		writeError(w, http.StatusUnauthorized, "Invalid Google token")
		return
	}
	email = normalizeEmail(email)

	uid, userData, err := h.lookupUserByEmail(r.Context(), email)
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}
	if userData == nil {
		// Auto-create user with Google OAuth sentinel as password hash.
		uid, err = h.createUser(r.Context(), email, googleOAuthNoPassword)
		if err != nil {
			writeError(w, http.StatusInternalServerError, err.Error())
			return
		}
		_ = sendWelcomeEmail(h.ResendAPIKey, h.FromEmail, email)
	}

	// Update picture URL on every Google login (re-write full row to work in local mode).
	userKey := database.CreateRowKey("user", uid)
	existingData, _ := h.Rows.ReadRow(r.Context(), database.TableUsers, userKey)
	if existingData != nil {
		_ = h.Rows.WriteRow(r.Context(), database.TableUsers, userKey, map[string]interface{}{
			"email":               database.DecodeString(existingData["email"]),
			"password_hash":       database.DecodeString(existingData["password_hash"]),
			"created_at":          database.DecodeInt(existingData["created_at"]),
			"profile_picture_url": pictureURL,
		})
	}

	pair, err := h.mintTokenPair(r.Context(), uid)
	if err != nil {
		writeError(w, http.StatusInternalServerError, "Failed to issue tokens")
		return
	}
	writeJSON(w, http.StatusOK, pair)
}

// Token handles POST /auth/token (OAuth2 form-encoded login, returns access token only)
func (h *AuthHandler) Token(w http.ResponseWriter, r *http.Request) {
	if err := r.ParseForm(); err != nil {
		writeError(w, http.StatusBadRequest, "Invalid form data")
		return
	}
	email := normalizeEmail(r.FormValue("username"))
	password := r.FormValue("password")

	uid, userData, err := h.lookupUserByEmail(r.Context(), email)
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}
	hashToVerify := dummyHash
	if userData != nil {
		hashToVerify = database.DecodeString(userData["password_hash"])
	}
	if !verifyPassword(password, hashToVerify) || userData == nil || hashToVerify == googleOAuthNoPassword {
		writeError(w, http.StatusUnauthorized, "Invalid credentials")
		return
	}

	ver := h.getVersion(r.Context(), uid)
	accessToken, err := h.mintAccessToken(uid, ver)
	if err != nil {
		writeError(w, http.StatusInternalServerError, "Failed to issue token")
		return
	}
	writeJSON(w, http.StatusOK, models.AccessTokenResponse{
		AccessToken: accessToken,
		TokenType:   "bearer",
	})
}

// Refresh handles POST /auth/refresh
func (h *AuthHandler) Refresh(w http.ResponseWriter, r *http.Request) {
	var req models.RefreshRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		writeError(w, http.StatusBadRequest, "Invalid request body")
		return
	}

	claims, err := h.parseRefreshToken(req.RefreshToken)
	if err != nil || claims.Type != "refresh" {
		writeError(w, http.StatusUnauthorized, "Invalid or expired refresh token")
		return
	}

	// Verify token is in store (not revoked).
	storeKey := fmt.Sprintf("rt:%s", claims.ID)
	storedHash, err := h.Tokens.Get(r.Context(), storeKey)
	if err != nil || storedHash == "" || storedHash != sha256hex(req.RefreshToken) {
		writeError(w, http.StatusUnauthorized, "Refresh token revoked or invalid")
		return
	}

	uid := claims.Subject
	if uid == "" {
		writeError(w, http.StatusUnauthorized, "Invalid token subject")
		return
	}
	if !h.checkVersion(r.Context(), uid, claims.Ver) {
		writeError(w, http.StatusUnauthorized, "Token invalidated")
		return
	}

	// Revoke old token.
	_ = h.Tokens.Delete(r.Context(), storeKey)

	pair, err := h.mintTokenPair(r.Context(), uid)
	if err != nil {
		writeError(w, http.StatusInternalServerError, "Failed to issue tokens")
		return
	}
	writeJSON(w, http.StatusOK, pair)
}

// Logout handles POST /auth/logout
func (h *AuthHandler) Logout(w http.ResponseWriter, r *http.Request) {
	var req models.RefreshRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		writeError(w, http.StatusBadRequest, "Invalid request body")
		return
	}
	claims, err := h.parseRefreshToken(req.RefreshToken)
	if err == nil && claims.Type == "refresh" {
		storeKey := fmt.Sprintf("rt:%s", claims.ID)
		_ = h.Tokens.Delete(r.Context(), storeKey)
	}
	w.WriteHeader(http.StatusNoContent)
}

// GetMe handles GET /auth/me
func (h *AuthHandler) GetMe(w http.ResponseWriter, r *http.Request) {
	uid, _ := UserIDFromCtx(r.Context())
	userKey := database.CreateRowKey("user", uid)
	data, err := h.Rows.ReadRow(r.Context(), database.TableUsers, userKey)
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}
	if data == nil {
		writeError(w, http.StatusNotFound, "User not found")
		return
	}
	writeJSON(w, http.StatusOK, userReadFromData(uid, data))
}

// GetMyAccounts handles GET /auth/me/accounts
func (h *AuthHandler) GetMyAccounts(w http.ResponseWriter, r *http.Request) {
	uid, _ := UserIDFromCtx(r.Context())

	rows, err := h.Rows.PrefixScan(r.Context(), database.TableAccounts, "account#", 10000)
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}

	var accounts []models.BalanceRead
	for _, row := range rows {
		if database.DecodeString(row.Data["user_id"]) != uid {
			continue
		}
		// Extract account_id from the row key "account#<padded_id>"
		parts := strings.SplitN(row.RowKey, "#", 2)
		if len(parts) != 2 {
			continue
		}
		accounts = append(accounts, models.BalanceRead{
			AccountID: parts[1],
			Balance:   database.DecodeFloat(row.Data["balance"]),
			Currency:  database.DecodeString(row.Data["currency"]),
			Version:   database.DecodeInt(row.Data["version"]),
		})
	}
	if accounts == nil {
		accounts = []models.BalanceRead{}
	}
	writeJSON(w, http.StatusOK, accounts)
}


// ChangePassword handles POST /auth/change-password
func (h *AuthHandler) ChangePassword(w http.ResponseWriter, r *http.Request) {
	uid, _ := UserIDFromCtx(r.Context())

	var req models.ChangePasswordRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		writeError(w, http.StatusBadRequest, "Invalid request body")
		return
	}
	if !validatePassword(req.NewPassword) {
		writeError(w, http.StatusBadRequest, "New password must be 8-128 characters")
		return
	}

	userKey := database.CreateRowKey("user", uid)
	data, err := h.Rows.ReadRow(r.Context(), database.TableUsers, userKey)
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}
	if data == nil {
		writeError(w, http.StatusNotFound, "User not found")
		return
	}

	currentHash := database.DecodeString(data["password_hash"])
	if currentHash == googleOAuthNoPassword || !verifyPassword(req.CurrentPassword, currentHash) {
		writeError(w, http.StatusUnauthorized, "Current password is incorrect")
		return
	}

	newHash, err := hashPassword(req.NewPassword)
	if err != nil {
		writeError(w, http.StatusInternalServerError, "Failed to hash password")
		return
	}

	email := database.DecodeString(data["email"])
	createdAt := database.DecodeInt(data["created_at"])
	if err := h.Rows.WriteRow(r.Context(), database.TableUsers, userKey, map[string]interface{}{
		"email":         email,
		"password_hash": newHash,
		"created_at":    createdAt,
	}); err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}
	h.incrementVersion(r.Context(), uid)
	_ = sendPasswordResetConfirmationEmail(h.ResendAPIKey, h.FromEmail, email)
	w.WriteHeader(http.StatusNoContent)
}

// SetPassword handles POST /auth/set-password — for Google OAuth users adding a password.
func (h *AuthHandler) SetPassword(w http.ResponseWriter, r *http.Request) {
	uid, _ := UserIDFromCtx(r.Context())

	var req models.SetPasswordRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		writeError(w, http.StatusBadRequest, "Invalid request body")
		return
	}
	if !validatePassword(req.NewPassword) {
		writeError(w, http.StatusBadRequest, "New password must be 8-128 characters")
		return
	}

	userKey := database.CreateRowKey("user", uid)
	data, err := h.Rows.ReadRow(r.Context(), database.TableUsers, userKey)
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}
	if data == nil {
		writeError(w, http.StatusNotFound, "User not found")
		return
	}

	currentHash := database.DecodeString(data["password_hash"])
	if currentHash != googleOAuthNoPassword {
		writeError(w, http.StatusBadRequest, "Password already set, use change-password instead")
		return
	}

	newHash, err := hashPassword(req.NewPassword)
	if err != nil {
		writeError(w, http.StatusInternalServerError, "Failed to hash password")
		return
	}

	email := database.DecodeString(data["email"])
	createdAt := database.DecodeInt(data["created_at"])
	if err := h.Rows.WriteRow(r.Context(), database.TableUsers, userKey, map[string]interface{}{
		"email":         email,
		"password_hash": newHash,
		"created_at":    createdAt,
	}); err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

// ForgotPassword handles POST /auth/forgot-password
func (h *AuthHandler) ForgotPassword(w http.ResponseWriter, r *http.Request) {
	var req models.ForgotPasswordRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		writeError(w, http.StatusBadRequest, "Invalid request body")
		return
	}
	if err := verifyRecaptcha(h.RecaptchaSecretKey, req.RecaptchaToken); err != nil {
		writeError(w, http.StatusBadRequest, "reCAPTCHA verification failed")
		return
	}
	req.Email = normalizeEmail(req.Email)

	uid, userData, err := h.lookupUserByEmail(r.Context(), req.Email)
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}
	// Always return 202 regardless of whether user exists (no enumeration).
	w.WriteHeader(http.StatusAccepted)

	if userData == nil {
		return
	}

	// Generate a secure random token.
	rawToken := randomHex(8)
	storeKey := fmt.Sprintf("pr:%s", sha256hex(rawToken))
	_ = h.Tokens.Set(r.Context(), storeKey, uid, h.ResetExpiry)

	_ = sendPasswordResetEmail(h.ResendAPIKey, h.FromEmail, req.Email, rawToken, int(h.ResetExpiry.Minutes()))
}

// ResetPassword handles POST /auth/reset-password
func (h *AuthHandler) ResetPassword(w http.ResponseWriter, r *http.Request) {
	var req models.ResetPasswordRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		writeError(w, http.StatusBadRequest, "Invalid request body")
		return
	}
	if !validatePassword(req.NewPassword) {
		writeError(w, http.StatusBadRequest, "Password must be 8-128 characters")
		return
	}

	storeKey := fmt.Sprintf("pr:%s", sha256hex(req.Token))
	uidStr, err := h.Tokens.Get(r.Context(), storeKey)
	if err != nil || uidStr == "" {
		writeError(w, http.StatusBadRequest, "Invalid or expired reset token")
		return
	}
	uid := uidStr

	userKey := database.CreateRowKey("user", uid)
	data, err := h.Rows.ReadRow(r.Context(), database.TableUsers, userKey)
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}
	if data == nil {
		writeError(w, http.StatusNotFound, "User not found")
		return
	}

	newHash, err := hashPassword(req.NewPassword)
	if err != nil {
		writeError(w, http.StatusInternalServerError, "Failed to hash password")
		return
	}

	email := database.DecodeString(data["email"])
	createdAt := database.DecodeInt(data["created_at"])
	if err := h.Rows.WriteRow(r.Context(), database.TableUsers, userKey, map[string]interface{}{
		"email":         email,
		"password_hash": newHash,
		"created_at":    createdAt,
	}); err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}

	_ = h.Tokens.Delete(r.Context(), storeKey)
	h.incrementVersion(r.Context(), uid)
	_ = sendPasswordResetConfirmationEmail(h.ResendAPIKey, h.FromEmail, email)
	w.WriteHeader(http.StatusNoContent)
}

// DeleteMe handles DELETE /auth/me
func (h *AuthHandler) DeleteMe(w http.ResponseWriter, r *http.Request) {
	uid, _ := UserIDFromCtx(r.Context())
	userKey := database.CreateRowKey("user", uid)
	data, err := h.Rows.ReadRow(r.Context(), database.TableUsers, userKey)
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}
	if data == nil {
		writeError(w, http.StatusNotFound, "User not found")
		return
	}
	email := database.DecodeString(data["email"])
	emailKey := fmt.Sprintf("user_email#%s", email)
	_ = h.Rows.DeleteRow(r.Context(), database.TableUsers, userKey)
	_ = h.Rows.DeleteRow(r.Context(), database.TableUsers, emailKey)
	_ = sendUserDeletedEmail(h.ResendAPIKey, h.FromEmail, email)
	w.WriteHeader(http.StatusNoContent)
}

// --- Internal helpers ---

func (h *AuthHandler) getVersion(ctx context.Context, userID string) int64 {
	s, _ := h.Tokens.Get(ctx, "uv:"+userID)
	v, _ := strconv.ParseInt(s, 10, 64)
	return v
}

func (h *AuthHandler) checkVersion(ctx context.Context, userID string, ver int64) bool {
	return h.getVersion(ctx, userID) == ver
}

func (h *AuthHandler) incrementVersion(ctx context.Context, userID string) {
	_, _ = h.Tokens.Incr(ctx, "uv:"+userID)
}

func (h *AuthHandler) mintTokenPair(ctx context.Context, userID string) (models.TokenPair, error) {
	ver := h.getVersion(ctx, userID)
	access, err := h.mintAccessToken(userID, ver)
	if err != nil {
		return models.TokenPair{}, err
	}
	refresh, err := h.mintRefreshToken(ctx, userID, ver)
	if err != nil {
		return models.TokenPair{}, err
	}
	return models.TokenPair{
		AccessToken:  access,
		RefreshToken: refresh,
		TokenType:    "bearer",
	}, nil
}

func fetchGoogleInfo(googleToken string) (email, pictureURL string, err error) {
	req, err := http.NewRequest("GET", "https://www.googleapis.com/oauth2/v3/userinfo", nil)
	if err != nil {
		return "", "", err
	}
	req.Header.Set("Authorization", "Bearer "+googleToken)

	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		return "", "", err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return "", "", fmt.Errorf("google returned %d", resp.StatusCode)
	}

	var info struct {
		Email   string `json:"email"`
		Picture string `json:"picture"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&info); err != nil {
		return "", "", err
	}
	if info.Email == "" {
		return "", "", fmt.Errorf("no email in Google response")
	}
	return info.Email, info.Picture, nil
}

func verifyRecaptcha(secretKey, token string) error {
	if secretKey == "" {
		return nil // bypass in local dev
	}
	resp, err := http.PostForm("https://www.google.com/recaptcha/api/siteverify",
		url.Values{"secret": {secretKey}, "response": {token}})
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	var result struct {
		Success bool `json:"success"`
	}
	json.NewDecoder(resp.Body).Decode(&result)
	if !result.Success {
		return fmt.Errorf("recaptcha failed")
	}
	return nil
}

func userNameFromEmail(email string) string {
	if i := strings.Index(email, "@"); i > 0 {
		return email[:i]
	}
	return email
}

func sendEmail(apiKey, fromEmail, toEmail, subject, html string) error {
	body := map[string]interface{}{
		"from":    fromEmail,
		"to":      []string{toEmail},
		"subject": subject,
		"html":    html,
	}
	bodyBytes, _ := json.Marshal(body)
	req, err := http.NewRequest("POST", "https://api.resend.com/emails", bytes.NewReader(bodyBytes))
	if err != nil {
		return err
	}
	req.Header.Set("Authorization", "Bearer "+apiKey)
	req.Header.Set("Content-Type", "application/json")
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	if resp.StatusCode >= 400 {
		respBody, _ := io.ReadAll(resp.Body)
		return fmt.Errorf("resend returned %d: %s", resp.StatusCode, string(respBody))
	}
	return nil
}

func sendWelcomeEmail(apiKey, fromEmail, toEmail string) error {
	if apiKey == "" {
		fmt.Printf("[WELCOME EMAIL to %s] No API key, skipping\n", toEmail)
		return nil
	}
	html := strings.ReplaceAll(welcomeTemplate, "{{user_name}}", userNameFromEmail(toEmail))
	return sendEmail(apiKey, fromEmail, toEmail, "Welcome to Orion", html)
}

func sendPasswordResetConfirmationEmail(apiKey, fromEmail, toEmail string) error {
	if apiKey == "" {
		fmt.Printf("[PASSWORD CHANGED EMAIL to %s] No API key, skipping\n", toEmail)
		return nil
	}
	html := strings.ReplaceAll(passwordResetConfirmationTemplate, "{{user_name}}", userNameFromEmail(toEmail))
	return sendEmail(apiKey, fromEmail, toEmail, "Your Password Was Changed", html)
}

func sendUserDeletedEmail(apiKey, fromEmail, toEmail string) error {
	if apiKey == "" {
		fmt.Printf("[ACCOUNT DELETED EMAIL to %s] No API key, skipping\n", toEmail)
		return nil
	}
	html := strings.ReplaceAll(userDeletedTemplate, "{{user_name}}", userNameFromEmail(toEmail))
	return sendEmail(apiKey, fromEmail, toEmail, "Your Orion Account Has Been Deleted", html)
}

func sendPasswordResetEmail(apiKey, fromEmail, toEmail, token string, expireMinutes int) error {
	if apiKey == "" {
		fmt.Printf("Password reset token for %s: %s\n", toEmail, token)
		return nil
	}
	html := strings.ReplaceAll(passwordResetTemplate, "{{reset_token}}", token)
	html = strings.ReplaceAll(html, "{{expire_minutes}}", strconv.Itoa(expireMinutes))
	html = strings.ReplaceAll(html, "{{user_name}}", userNameFromEmail(toEmail))
	return sendEmail(apiKey, fromEmail, toEmail, "Reset Your Password", html)
}

package main

import (
	"os"
	"strconv"
)

// Config holds application configuration loaded from environment variables.
type Config struct {
	UseLocalDB               bool
	ProjectID                string
	InstanceID               string
	APITitle                 string
	APIVersion               string
	Port                     string
	AccessSecretKey          string
	RefreshSecretKey         string
	AccessTokenExpireMinutes int
	RefreshTokenExpireDays   int
	ResetTokenExpireMinutes  int
	RedisURL                 string
	UseRedis                 *bool
	ResendAPIKey             string
	ResetPasswordURL         string
	FromEmail                string
	RecaptchaSecretKey       string
	ServiceAuthKey           string
}

// LoadConfig reads configuration from environment variables.
func LoadConfig() *Config {
	cfg := &Config{
		UseLocalDB: getEnvBool("USE_LOCAL_DB", false),
		ProjectID:  getEnv("BIGTABLE_PROJECT_ID", ""),
		InstanceID: getEnv("BIGTABLE_INSTANCE_ID", ""),
		APITitle:   getEnv("API_TITLE", "Trading Platform API"),
		APIVersion: getEnv("API_VERSION", "0.1.0"),
		Port:       getEnv("PORT", "8080"),

		AccessSecretKey:          getEnv("ACCESS_SECRET_KEY", "CHANGE_ME_access_secret"),
		RefreshSecretKey:         getEnv("REFRESH_SECRET_KEY", "CHANGE_ME_refresh_secret"),
		AccessTokenExpireMinutes: getEnvInt("ACCESS_TOKEN_EXPIRE_MINUTES", 15),
		RefreshTokenExpireDays:   getEnvInt("REFRESH_TOKEN_EXPIRE_DAYS", 30),
		ResetTokenExpireMinutes:  getEnvInt("RESET_TOKEN_EXPIRE_MINUTES", 30),

		RedisURL: getEnv("REDIS_URL", "redis://localhost:6379/0"),
		UseRedis: getEnvBoolPtr("USE_REDIS"),

		ResendAPIKey:       getEnv("RESEND_API_KEY", ""),
		FromEmail:          getEnv("FROM_EMAIL", "noreply@example.com"),
		RecaptchaSecretKey: getEnv("RECAPTCHA_SECRET_KEY", ""),
		ServiceAuthKey:     getEnv("SERVICE_AUTH_KEY", ""),
	}
	return cfg
}

func getEnv(key, fallback string) string {
	if val, ok := os.LookupEnv(key); ok {
		return val
	}
	return fallback
}

func getEnvBool(key string, fallback bool) bool {
	val, ok := os.LookupEnv(key)
	if !ok {
		return fallback
	}
	return val == "true" || val == "1" || val == "yes"
}

func getEnvInt(key string, fallback int) int {
	val, ok := os.LookupEnv(key)
	if !ok {
		return fallback
	}
	n, err := strconv.Atoi(val)
	if err != nil {
		return fallback
	}
	return n
}

func getEnvBoolPtr(key string) *bool {
	val, ok := os.LookupEnv(key)
	if !ok {
		return nil
	}
	b := val == "true" || val == "1" || val == "yes"
	return &b
}

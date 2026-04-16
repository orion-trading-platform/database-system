package handlers

import (
	"context"
	"strconv"
	"sync"
	"time"

	"github.com/redis/go-redis/v9"
)

// TokenStore persists short-lived token references (refresh tokens, password reset tokens).
type TokenStore interface {
	Set(ctx context.Context, key, value string, ttl time.Duration) error
	Get(ctx context.Context, key string) (string, error) // returns "", nil if key is missing
	Delete(ctx context.Context, key string) error
	Incr(ctx context.Context, key string) (int64, error)
}

// RedisTokenStore wraps a Redis client.
type RedisTokenStore struct {
	client *redis.Client
}

func (s *RedisTokenStore) Set(ctx context.Context, key, value string, ttl time.Duration) error {
	return s.client.Set(ctx, key, value, ttl).Err()
}

func (s *RedisTokenStore) Get(ctx context.Context, key string) (string, error) {
	val, err := s.client.Get(ctx, key).Result()
	if err == redis.Nil {
		return "", nil
	}
	return val, err
}

func (s *RedisTokenStore) Delete(ctx context.Context, key string) error {
	return s.client.Del(ctx, key).Err()
}

func (s *RedisTokenStore) Incr(ctx context.Context, key string) (int64, error) {
	return s.client.Incr(ctx, key).Result()
}

// InMemoryTokenStore is a dev-only in-memory store with TTL support.
type InMemoryTokenStore struct {
	mu      sync.Mutex
	entries map[string]memEntry
}

type memEntry struct {
	value     string
	expiresAt time.Time
}

func newInMemoryTokenStore() *InMemoryTokenStore {
	return &InMemoryTokenStore{entries: make(map[string]memEntry)}
}

func (s *InMemoryTokenStore) Set(_ context.Context, key, value string, ttl time.Duration) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.entries[key] = memEntry{value: value, expiresAt: time.Now().Add(ttl)}
	return nil
}

func (s *InMemoryTokenStore) Get(_ context.Context, key string) (string, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	e, ok := s.entries[key]
	if !ok || time.Now().After(e.expiresAt) {
		delete(s.entries, key)
		return "", nil
	}
	return e.value, nil
}

func (s *InMemoryTokenStore) Delete(_ context.Context, key string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	delete(s.entries, key)
	return nil
}

func (s *InMemoryTokenStore) Incr(_ context.Context, key string) (int64, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	var cur int64
	if e, ok := s.entries[key]; ok {
		cur, _ = strconv.ParseInt(e.value, 10, 64)
	}
	cur++
	s.entries[key] = memEntry{value: strconv.FormatInt(cur, 10), expiresAt: time.Now().Add(100 * 365 * 24 * time.Hour)}
	return cur, nil
}

// NewTokenStore returns a RedisTokenStore if Redis is reachable, otherwise falls back to in-memory.
func NewTokenStore(redisURL string, useRedis *bool) TokenStore {
	if useRedis != nil && !*useRedis {
		return newInMemoryTokenStore()
	}
	opt, err := redis.ParseURL(redisURL)
	if err != nil {
		return newInMemoryTokenStore()
	}
	client := redis.NewClient(opt)
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
	defer cancel()
	if err := client.Ping(ctx).Err(); err != nil {
		return newInMemoryTokenStore()
	}
	return &RedisTokenStore{client: client}
}

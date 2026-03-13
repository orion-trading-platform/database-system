package main

import (
	"os"
)

// Config holds application configuration loaded from environment variables.
type Config struct {
	UseLocalDB bool
	ProjectID  string
	InstanceID string
	APITitle   string
	APIVersion string
	Port       string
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

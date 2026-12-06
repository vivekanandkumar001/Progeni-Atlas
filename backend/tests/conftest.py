import os

# Provide deterministic fallback secrets for clean CI / local unit-test checkouts
# where no `.env` file is present and `app.config.Settings` initializes on import.
os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("OTP_PEPPER", "ci-test-otp-pepper")
os.environ.setdefault("JWT_SECRET", "ci-test-jwt-secret")
os.environ.setdefault("SWAMI_SECRET_KEY", "ci-test-swami-secret")

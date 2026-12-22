# Relay simulator

Run `npm ci && npm test` in `server/`. The tests create a private temporary
SQLite database and throwaway TLS certificate, and exchange synthetic PCM
between two WebSocket clients through the actual relay. Tests use loopback
only and clear the temporary state when finished.

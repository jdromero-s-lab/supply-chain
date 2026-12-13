package main

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"io"
	"net/http"
	"strconv"
	"time"
)

const (
	maxEchoBytes = 64 << 10 // 64 KiB
	maxCPUIters  = 10_000_000
	maxAllocKB   = 64 << 10 // 64 MiB
)

func newMux() *http.ServeMux {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /healthz", healthz)
	mux.HandleFunc("GET /v1/ping", ping)
	mux.HandleFunc("POST /v1/echo", echo)
	mux.HandleFunc("GET /v1/cpu", cpu)
	mux.HandleFunc("GET /v1/alloc", alloc)
	return mux
}

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}

func healthz(w http.ResponseWriter, _ *http.Request) {
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write([]byte("ok"))
}

// ping: respuesta JSON minima; mide el overhead base de net/http + runtime.
func ping(w http.ResponseWriter, _ *http.Request) {
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "ts": time.Now().UnixNano()})
}

// echo: decode + encode de un JSON arbitrario (~1 KB tipico); mide parsing/alloc por request.
func echo(w http.ResponseWriter, r *http.Request) {
	body, err := io.ReadAll(http.MaxBytesReader(w, r.Body, maxEchoBytes))
	if err != nil {
		writeJSON(w, http.StatusRequestEntityTooLarge, map[string]string{"error": "body too large"})
		return
	}
	var v any
	if err := json.Unmarshal(body, &v); err != nil {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": "invalid json"})
		return
	}
	writeJSON(w, http.StatusOK, v)
}

// cpu: unidad de CPU calibrable (iters rondas de sha256 encadenadas).
func cpu(w http.ResponseWriter, r *http.Request) {
	iters := queryInt(r, "iters", 1000, 1, maxCPUIters)
	sum := sha256.Sum256([]byte("sf-lab"))
	for i := 0; i < iters; i++ {
		sum = sha256.Sum256(sum[:])
	}
	writeJSON(w, http.StatusOK, map[string]any{"iters": iters, "sum": hex.EncodeToString(sum[:8])})
}

// alloc: presion de memoria (kb KiB asignados y tocados, liberables tras la respuesta).
func alloc(w http.ResponseWriter, r *http.Request) {
	kb := queryInt(r, "kb", 64, 1, maxAllocKB)
	buf := make([]byte, kb<<10)
	var acc byte
	for i := 0; i < len(buf); i += 4096 { // tocar cada pagina para forzar residencia
		buf[i] = byte(i >> 12)
		acc ^= buf[i]
	}
	writeJSON(w, http.StatusOK, map[string]any{"kb": kb, "acc": acc})
}

func queryInt(r *http.Request, key string, def, lo, hi int) int {
	s := r.URL.Query().Get(key)
	if s == "" {
		return def
	}
	n, err := strconv.Atoi(s)
	if err != nil {
		return def
	}
	return min(max(n, lo), hi)
}

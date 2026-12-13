package main

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func do(t *testing.T, method, target, body string) *httptest.ResponseRecorder {
	t.Helper()
	req := httptest.NewRequest(method, target, strings.NewReader(body))
	rec := httptest.NewRecorder()
	newMux().ServeHTTP(rec, req)
	return rec
}

func TestHealthzAndPing(t *testing.T) {
	if got := do(t, "GET", "/healthz", "").Code; got != http.StatusOK {
		t.Fatalf("healthz = %d", got)
	}
	rec := do(t, "GET", "/v1/ping", "")
	if rec.Code != http.StatusOK || !strings.Contains(rec.Body.String(), `"ok":true`) {
		t.Fatalf("ping = %d %s", rec.Code, rec.Body.String())
	}
}

func TestEcho(t *testing.T) {
	rec := do(t, "POST", "/v1/echo", `{"a":1,"b":["x","y"]}`)
	if rec.Code != http.StatusOK || !strings.Contains(rec.Body.String(), `"b":["x","y"]`) {
		t.Fatalf("echo = %d %s", rec.Code, rec.Body.String())
	}
	if got := do(t, "POST", "/v1/echo", `{bad`).Code; got != http.StatusBadRequest {
		t.Fatalf("invalid json = %d", got)
	}
	big := strings.Repeat("a", maxEchoBytes+10)
	if got := do(t, "POST", "/v1/echo", `"`+big+`"`).Code; got != http.StatusRequestEntityTooLarge {
		t.Fatalf("oversize = %d", got)
	}
}

func TestCPUAndAllocAreCapped(t *testing.T) {
	if rec := do(t, "GET", "/v1/cpu?iters=99999999999", ""); rec.Code != http.StatusOK {
		t.Fatalf("cpu = %d", rec.Code)
	}
	if rec := do(t, "GET", "/v1/alloc?kb=-5", ""); !strings.Contains(rec.Body.String(), `"kb":1`) {
		t.Fatalf("alloc lower bound: %s", rec.Body.String())
	}
}

func TestProcessCPUUsecIncreasesWithWork(t *testing.T) {
	before := processCPUUsec()
	do(t, "GET", "/v1/cpu?iters=2000000", "")
	if after := processCPUUsec(); after <= before {
		t.Fatalf("cpu usec no aumentó: %d -> %d", before, after)
	}
}

func TestQueryInt(t *testing.T) {
	r := httptest.NewRequest("GET", "/x?n=abc", nil)
	if got := queryInt(r, "n", 7, 1, 10); got != 7 {
		t.Fatalf("default = %d", got)
	}
}

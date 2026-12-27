# Imagen base de build para servicios Go del lab. Upstream pinneado por digest
# (Dependabot propone las actualizaciones; el rebuild semanal recoge parches).
FROM golang:1.27.5-bookworm@sha256:d545147393d9f53226bb60624f0f53a6173493c9d3eb456ec800e15b9152036e

ENV CGO_ENABLED=0 \
    GOFLAGS=-trimpath \
    GOTOOLCHAIN=local

LABEL org.opencontainers.image.title="sf-go-builder" \
      org.opencontainers.image.description="Base de build Go para la software factory" \
      org.opencontainers.image.source="https://github.com/jdromero-s-lab/supply-chain" \
      org.opencontainers.image.vendor="jdromero-s-lab"

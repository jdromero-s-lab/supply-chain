# Imagen base de build para servicios Go del lab. Upstream pinneado por digest
# (Dependabot propone las actualizaciones; el rebuild semanal recoge parches).
FROM golang:1.27.5-bookworm@sha256:d4287285014a0f2664e06158c254c19ac707abbdc2120e66cf6a5b6b6d29ed8f

ENV CGO_ENABLED=0 \
    GOFLAGS=-trimpath \
    GOTOOLCHAIN=local

LABEL org.opencontainers.image.title="sf-go-builder" \
      org.opencontainers.image.description="Base de build Go para la software factory" \
      org.opencontainers.image.source="https://github.com/jdromero-s-lab/supply-chain" \
      org.opencontainers.image.vendor="jdromero-s-lab"

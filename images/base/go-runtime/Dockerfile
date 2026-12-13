# Imagen base de runtime para APIs Go: distroless static, usuario nonroot (65532), sin shell.
FROM gcr.io/distroless/static-debian12:nonroot@sha256:afa5c872c891853ca7fcf1f12c3edb23f7eeef36189728842dd51042ff57f7ab

LABEL org.opencontainers.image.title="sf-go-runtime" \
      org.opencontainers.image.description="Runtime minimo para binarios Go estaticos" \
      org.opencontainers.image.source="https://github.com/jdromero-s-lab/supply-chain" \
      org.opencontainers.image.vendor="jdromero-s-lab"

USER 65532:65532

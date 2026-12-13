# Generador de carga del benchmark. Upstream pinneado por digest; pasa por el mismo pipeline
# de supply chain (SBOM, scan, attestations) que las imagenes de aplicacion.
FROM grafana/k6:latest@sha256:3d8e5c7f1d53ec59408c2ffbd9943602a0985ffcbd4a2430ec00f3ffca89796e

# El upstream (Alpine) suele ir por detras en parches del SO: se parchea aqui en vez de relajar el gate de scan.
USER root
RUN apk upgrade --no-cache
USER 12345

COPY scenarios/ /scripts/

LABEL org.opencontainers.image.title="sf-bench-k6" \
      org.opencontainers.image.source="https://github.com/jdromero-s-lab/supply-chain" \
      org.opencontainers.image.vendor="jdromero-s-lab"

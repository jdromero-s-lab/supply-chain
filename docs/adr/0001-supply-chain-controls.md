# ADR 0001 — Controles de supply chain de la PoC

- Estado: aceptado
- Fecha: 2026-12-13

## Decisión
1. **Bases propias** (`base/go-builder`, `base/go-runtime`) construidas desde upstream pinneado por **digest**; las apps las consumen por digest resuelto en el workflow, de modo que el digest exacto queda en la provenance.
2. **Runtime distroless/static nonroot**: sin shell ni gestor de paquetes, usuario 65532.
3. **SBOM** SPDX con Syft, **scan** con Grype (falla ante CRITICAL con fix disponible) y **provenance + attestation de SBOM** keyless con Sigstore, almacenadas en el ACR junto a la imagen.
4. Los tags móviles (`stable`) solo se promueven tras pasar todos los controles; las imágenes se identifican por `sha-<commit>` y digest.
5. Actions pinneadas por SHA + Dependabot; rebuild semanal de bases para recoger parches upstream.

## Consecuencias
- Un compromiso upstream anterior al pin se hereda hasta que el scan/Dependabot lo detecte; la attestation permite auditarlo a posteriori.
- Los PRs no tienen credenciales de Azure; el push de imágenes solo ocurre desde `main` vía environment `build`.

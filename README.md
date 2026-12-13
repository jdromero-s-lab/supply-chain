# supply-chain

Cadena de suministro del laboratorio de software factory: imágenes base controladas y medición de su consumo en Azure Container Apps para construir un **modelo teórico de costo computacional** verificado en la práctica.

## Qué hay
- `images/base/` — imágenes base propias (`go-builder`, `go-runtime` distroless nonroot), pinneadas por digest.
- `apps/go-api-ref/` — API Go de referencia (stdlib) con endpoints calibrables y métricas de runtime/cgroup por stdout.
- `.github/workflows/` — build con SBOM (Syft), scan (Grype, gate en CRITICAL con fix), provenance + attestation de SBOM (Sigstore keyless) y promoción del tag `stable` solo si pasan los controles.
- `bench/`, `analysis/`, `experiments/`, `model/` — benchmark en Container Apps (Consumption), análisis y perfil teórico.

## Verificar una imagen
```bash
gh attestation verify oci://<acr>.azurecr.io/apps/go-api-ref@<digest> --owner jdromero-s-lab
```

## Seguridad del repo (público)
Sin secretos en código; IDs de Azure en variables. CI de PRs sin credenciales de Azure. OIDC solo por environment (`build` sin revisor, `bench` con revisor y solo rama `main`). Actions pinneadas por SHA, Dependabot, secret scanning + push protection.

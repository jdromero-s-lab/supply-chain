# Los dos argumentos son obligatorios y se resuelven por digest en el workflow
# (<acr>/base/go-builder@sha256:..., <acr>/base/go-runtime@sha256:...): el digest queda en la provenance.
ARG BUILDER_IMAGE
ARG RUNTIME_IMAGE

FROM ${BUILDER_IMAGE} AS build
WORKDIR /src
COPY go.mod ./
COPY *.go ./
RUN CGO_ENABLED=0 go build -trimpath -ldflags="-s -w" -o /out/api .

FROM ${RUNTIME_IMAGE}
COPY --from=build /out/api /api
EXPOSE 8080
ENTRYPOINT ["/api"]

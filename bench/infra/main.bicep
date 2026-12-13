targetScope = 'resourceGroup'

@description('Resource ID del Container Apps environment (lo aprovisiona el repo platform).')
param caeId string

@description('Login server del ACR.')
param acrLoginServer string

@description('Resource ID de la identidad administrada con AcrPull.')
param acrPullIdentityId string

@description('Imagen de la API por digest: <acr>/apps/go-api-ref@sha256:...')
param appImage string

@description('Imagen de k6 por digest: <acr>/bench/k6@sha256:...')
param k6Image string

@description('Identificador de la corrida (se usa como tag).')
param runId string

param location string = resourceGroup().location

var cfg = loadJsonContent('profiles.json')
var tags = {
  purpose: 'bench'
  experiment: 'EXP-001-go-api-base'
  runId: runId
  managedBy: 'bicep-stack'
}

var registries = [
  {
    server: acrLoginServer
    identity: acrPullIdentityId
  }
]
var identity = {
  type: 'UserAssigned'
  userAssignedIdentities: {
    '${acrPullIdentityId}': {}
  }
}

// Una app por perfil: min = max = 1 replica para medir la capacidad por replica.
resource apps 'Microsoft.App/containerApps@2025-01-01' = [for p in cfg.profiles: {
  name: 'ca-go-${p.id}'
  location: location
  tags: tags
  identity: identity
  properties: {
    environmentId: caeId
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      registries: registries
      ingress: {
        external: false
        targetPort: 8080
        transport: 'auto'
        allowInsecure: true
      }
    }
    template: {
      containers: [
        {
          name: 'api'
          image: appImage
          resources: {
            cpu: json('${p.cpu}')
            memory: '${p.memGi}Gi'
          }
          // GOMAXPROCS solo si el perfil lo define (c050u es el control sin fijar, H7).
          env: concat([
            { name: 'PORT', value: '8080' }
            { name: 'GOMEMLIMIT', value: '${p.goMemLimitMiB}MiB' }
          ], contains(p, 'gomaxprocs') ? [
            { name: 'GOMAXPROCS', value: string(p.gomaxprocs) }
          ] : [])
        }
      ]
      scale: {
        minReplicas: 1
        maxReplicas: 1
      }
    }
  }
}]

// App con autoscale (min 0) para cold start y scale-out.
resource autoscale 'Microsoft.App/containerApps@2025-01-01' = {
  name: 'ca-go-autoscale'
  location: location
  tags: tags
  identity: identity
  properties: {
    environmentId: caeId
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      registries: registries
      ingress: {
        external: false
        targetPort: 8080
        transport: 'auto'
        allowInsecure: true
      }
    }
    template: {
      containers: [
        {
          name: 'api'
          image: appImage
          resources: {
            cpu: json('${cfg.autoscale.cpu}')
            memory: '${cfg.autoscale.memGi}Gi'
          }
          env: [
            { name: 'PORT', value: '8080' }
            { name: 'GOMEMLIMIT', value: '${cfg.autoscale.goMemLimitMiB}MiB' }
            { name: 'GOMAXPROCS', value: string(cfg.autoscale.gomaxprocs) }
          ]
        }
      ]
      scale: {
        minReplicas: cfg.autoscale.minReplicas
        maxReplicas: cfg.autoscale.maxReplicas
        cooldownPeriod: cfg.autoscale.cooldownSeconds
        pollingInterval: 15
        rules: [
          {
            name: 'http-concurrency'
            http: {
              metadata: {
                concurrentRequests: string(cfg.autoscale.concurrentRequests)
              }
            }
          }
        ]
      }
    }
  }
}

// Generador de carga: Container Apps Job manual en el MISMO environment (latencia de red minima).
// Cada ejecucion se lanza con --image/--args/--env-vars desde el workflow.
resource k6 'Microsoft.App/jobs@2025-01-01' = {
  name: 'job-k6'
  location: location
  tags: tags
  identity: identity
  properties: {
    environmentId: caeId
    workloadProfileName: 'Consumption'
    configuration: {
      triggerType: 'Manual'
      replicaTimeout: 7200
      replicaRetryLimit: 0
      manualTriggerConfig: {
        parallelism: 1
        replicaCompletionCount: 1
      }
      registries: registries
    }
    template: {
      containers: [
        {
          name: 'k6'
          image: k6Image
          resources: {
            cpu: json('${cfg.generator.cpu}')
            memory: '${cfg.generator.memGi}Gi'
          }
        }
      ]
    }
  }
}

output appNames array = [for (p, i) in cfg.profiles: apps[i].name]
output autoscaleName string = autoscale.name
output jobName string = k6.name

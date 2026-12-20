using './main.bicep'

param environmentName = 'dev'
param appPrefix = 'boston'
param minReplicas = 0
param maxReplicas = 3
param useMultipleRevisions = false
param keyVaultSecretName = 'validation-api-key'

{{/*
Broker de inferência (change broker-no-chart). O nome do Service não pode ser
"<fullname>-inference-broker": com fullnameOverride=appaiforge, o Kubernetes injetaria
APPAIFORGE_INFERENCE_BROKER_PORT=tcp://... nos Pods do namespace, e o portal não subiria.
*/}}
{{- define "appaiforge-portal.brokerName" -}}
{{- printf "%s-broker" (include "appaiforge-portal.fullname" . | trunc 56 | trimSuffix "-") -}}
{{- end -}}

{{- define "appaiforge-portal.litellmName" -}}
{{- printf "%s-litellm" (include "appaiforge-portal.fullname" . | trunc 55 | trimSuffix "-") -}}
{{- end -}}

{{- define "appaiforge-portal.brokerPodLabels" -}}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/component: inference-broker
{{- end -}}

{{- define "appaiforge-portal.litellmPodLabels" -}}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/component: litellm
{{- end -}}

{{- define "appaiforge-portal.litellmBaseUrl" -}}
{{- if .Values.inferenceBroker.litellm.create -}}
http://{{ include "appaiforge-portal.litellmName" . }}.{{ .Release.Namespace }}.svc.cluster.local:4000
{{- else -}}
{{- trimSuffix "/" .Values.inferenceBroker.litellm.baseUrl -}}
{{- end -}}
{{- end -}}

{{/* O que portal e broker precisam, iguais, para falar com o LiteLLM e entre si. */}}
{{- define "appaiforge-portal.brokerCredentialEnv" -}}
- name: APPAIFORGE_LITELLM_BASE_URL
  value: {{ include "appaiforge-portal.litellmBaseUrl" . | quote }}
- name: APPAIFORGE_LITELLM_API_KEY
  valueFrom:
    secretKeyRef:
      name: {{ include "appaiforge-portal.secretName" . }}
      key: litellmMasterKey
- name: APPAIFORGE_INFERENCE_BROKER_SERVICE_TOKEN
  valueFrom:
    secretKeyRef:
      name: {{ include "appaiforge-portal.secretName" . }}
      key: inferenceBrokerServiceToken
{{- end -}}

{{- define "appaiforge-portal.validateBroker" -}}
{{- $b := .Values.inferenceBroker | default dict -}}
{{- if $b.enabled -}}
{{- if not $b.litellm -}}
{{- fail "faltam valores de inferenceBroker: com --reuse-values, o Helm não traz os valores novos do chart; use --reset-then-reuse-values" -}}
{{- end -}}
{{- if eq .Values.portal.installationRole "production" -}}
{{- fail "inferenceBroker.enabled=true não tem uso com portal.installationRole=production: um portal de produção não roda agentes, e só eles usam o broker" -}}
{{- end -}}
{{- if and (not $b.litellm.create) (not (regexMatch "^https?://[^/]+" (default "" $b.litellm.baseUrl))) -}}
{{- fail "inferenceBroker.litellm.create=false exige inferenceBroker.litellm.baseUrl, com http:// ou https://" -}}
{{- end -}}
{{- if and (not $b.litellm.create) (not .Values.secrets.existingSecret) (not .Values.secrets.litellmMasterKey) -}}
{{- fail "inferenceBroker.litellm.create=false exige a chave mestra desse LiteLLM, em secrets.litellmMasterKey ou no secrets.existingSecret" -}}
{{- end -}}
{{- if and $b.litellm.create (or (eq .Values.postgres.user "litellm") (eq .Values.postgres.database "litellm")) -}}
{{- fail "postgres.user e postgres.database não podem ser \"litellm\" com o broker ligado: o nome é do usuário e do banco do LiteLLM" -}}
{{- end -}}
{{- with .Values.secrets.litellmDbPassword -}}
{{- if not (regexMatch "^[A-Za-z0-9]+$" .) -}}
{{- fail "secrets.litellmDbPassword só pode ter letras e números: ela entra numa URL" -}}
{{- end -}}
{{- end -}}
{{- with .Values.secrets.existingSecret -}}
{{- /* fora do cluster (helm template) o lookup volta vazio, e nada é conferido */ -}}
{{- $found := lookup "v1" "Secret" $.Release.Namespace . -}}
{{- if $found -}}
{{- range $key := concat (list "inferenceBrokerServiceToken" "litellmMasterKey") (ternary (list "litellmDbPassword") list $b.litellm.create) -}}
{{- if not (hasKey ($found.data | default dict) $key) -}}
{{- fail (printf "o Secret %s não tem a chave %s, que o broker de inferência exige" $.Values.secrets.existingSecret $key) -}}
{{- end -}}
{{- end -}}
{{- end -}}
{{- end -}}
{{- with .Values.secrets.litellmMasterKey -}}
{{- if not (hasPrefix "sk-" .) -}}
{{- fail "secrets.litellmMasterKey precisa começar com sk-: é o formato que o LiteLLM aceita" -}}
{{- end -}}
{{- end -}}
{{- end -}}
{{- end -}}

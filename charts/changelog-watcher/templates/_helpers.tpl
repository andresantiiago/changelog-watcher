{{- define "cw.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "cw.fullname" -}}
{{- if .Values.fullnameOverride -}}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- $name := default .Chart.Name .Values.nameOverride -}}
{{- if contains $name .Release.Name -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{- define "cw.labels" -}}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" }}
{{ include "cw.selectorLabels" . }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end -}}

{{- define "cw.selectorLabels" -}}
app.kubernetes.io/name: {{ include "cw.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{/* Frontend: another name, so the backend's selectors (Service, NetworkPolicy, ServiceMonitor)
     never match its pods or Service. */}}
{{- define "cw.frontendSelectorLabels" -}}
app.kubernetes.io/name: {{ include "cw.name" . }}-frontend
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{- define "cw.frontendLabels" -}}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" }}
{{ include "cw.frontendSelectorLabels" . }}
app.kubernetes.io/version: {{ .Chart.Version | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end -}}

{{- define "cw.serviceAccountName" -}}
{{- if .Values.serviceAccount.create -}}
{{- default (include "cw.fullname" .) .Values.serviceAccount.name -}}
{{- else -}}
{{- default "default" .Values.serviceAccount.name -}}
{{- end -}}
{{- end -}}

{{- define "cw.secretName" -}}
{{- default (printf "%s-secrets" (include "cw.fullname" .)) .Values.secrets.existingSecret -}}
{{- end -}}

{{- define "cw.hasSeed" -}}
{{- if or .Values.seed.environments .Values.seed.projects .Values.seed.webhooks -}}true{{- end -}}
{{- end -}}

{{/* Service the Ingress/IngressRoute/HTTPRoute sends traffic to: the frontend (nginx, which
     proxies the API to the backend) when enabled, else the backend. Both use service.port. */}}
{{- define "cw.routeService" -}}
{{ include "cw.fullname" . }}{{ if .Values.frontend.enabled }}-frontend{{ end }}
{{- end -}}

{{/* IngressRoute/HTTPRoute: at least one host, only Prefix/Exact paths, and no backticks (they
     would break out of the Traefik rule, e.g. Host(`a`) || PathPrefix(`/`)). */}}
{{- define "cw.checkRouteHosts" -}}
{{- if not .Values.ingress.hosts }}{{ fail "ingress.hosts must not be empty" }}{{ end }}
{{- range .Values.ingress.hosts }}
{{- if contains "`" (toString .host) }}{{ fail "ingress.hosts: host must not contain backticks" }}{{ end }}
{{- if not .paths }}{{ fail "ingress.hosts: each host needs paths" }}{{ end }}
{{- range .paths }}
{{- if contains "`" (toString .path) }}{{ fail "ingress.hosts: path must not contain backticks" }}{{ end }}
{{- if not (has .pathType (list "Prefix" "Exact")) }}{{ fail (printf "ingress.hosts: pathType must be Prefix or Exact for %s (got %q)" $.Values.ingress.type .pathType) }}{{ end }}
{{- end }}
{{- end }}
{{- end -}}

{{/* Pod labels/annotations: global.<key> merged with the component's (the component wins on the
     same key), without the selector keys, which can never be overridden.
     Usage: include "cw.podMeta" (list $ "podLabels" .Values.backend) */}}
{{- define "cw.podMeta" -}}
{{- $root := index . 0 -}}{{- $key := index . 1 -}}{{- $component := index . 2 -}}
{{- $merged := merge (deepCopy (index $component $key | default dict)) (index $root.Values.global $key | default dict) -}}
{{- with omit $merged "app.kubernetes.io/name" "app.kubernetes.io/instance" }}{{ toYaml . }}{{ end -}}
{{- end -}}

{{/* registry/repository:tag; an empty registry or repository falls back to global.image.
     Usage: include "cw.image" (list $ .Values.image <default repository> <default tag>) */}}
{{- define "cw.image" -}}
{{- $root := index . 0 -}}{{- $image := index . 1 -}}
{{- $registry := $image.registry | default $root.Values.global.image.registry -}}
{{- $repository := $image.repository | default (index . 2) -}}
{{- if regexMatch "^([^/]*[.:][^/]*|localhost)/" $repository }}{{ fail (printf "image repository %q includes a registry: put it in image.registry/frontend.image.registry (or global.image.registry)" $repository) }}{{ end -}}
{{- printf "%s%s:%s" (ternary (printf "%s/" $registry) "" (ne $registry "")) $repository ($image.tag | default (index . 3) | toString) -}}
{{- end -}}

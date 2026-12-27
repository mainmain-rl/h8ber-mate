{{/* Chart name. */}}
{{- define "h8ber-mate.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/* Fully qualified app name. */}}
{{- define "h8ber-mate.fullname" -}}
{{- if .Values.fullnameOverride }}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- $name := default .Chart.Name .Values.nameOverride }}
{{- if contains $name .Release.Name }}
{{- .Release.Name | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" }}
{{- end }}
{{- end }}
{{- end }}

{{- define "h8ber-mate.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
{{- end }}

{{- define "h8ber-mate.labels" -}}
helm.sh/chart: {{ include "h8ber-mate.chart" . }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
app.kubernetes.io/part-of: h8ber-mate
{{- end }}

{{- define "h8ber-mate.selectorLabels" -}}
app.kubernetes.io/name: {{ include "h8ber-mate.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/component: app
{{- end }}

{{- define "h8ber-mate.postgresql.fullname" -}}
{{- printf "%s-postgresql" (include "h8ber-mate.fullname" .) | trunc 63 | trimSuffix "-" }}
{{- end }}

{{- define "h8ber-mate.postgresql.selectorLabels" -}}
app.kubernetes.io/name: {{ include "h8ber-mate.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/component: postgresql
{{- end }}

{{- define "h8ber-mate.serviceAccountName" -}}
{{- if .Values.serviceAccount.create }}
{{- default (include "h8ber-mate.fullname" .) .Values.serviceAccount.name }}
{{- else }}
{{- default "default" .Values.serviceAccount.name }}
{{- end }}
{{- end }}

{{- define "h8ber-mate.image" -}}
{{- printf "%s:%s" .Values.image.repository (default .Chart.AppVersion .Values.image.tag) }}
{{- end }}

{{/* Secret holding the admin credentials and the JWT key. */}}
{{- define "h8ber-mate.authSecretName" -}}
{{- default (include "h8ber-mate.fullname" .) .Values.auth.existingSecret }}
{{- end }}

{{/* Reads a key of a Secret this release already created, so generated values survive upgrades. */}}
{{- define "h8ber-mate.lookupSecretValue" -}}
{{- $secret := lookup "v1" "Secret" .namespace .name }}
{{- if and $secret $secret.data (hasKey $secret.data .key) }}
{{- index $secret.data .key | b64dec }}
{{- end }}
{{- end }}

{{/* Database host, port, user and database name, by database.type. */}}
{{- define "h8ber-mate.db.host" -}}
{{- if eq .Values.database.type "postgresql" }}
{{- include "h8ber-mate.postgresql.fullname" . }}
{{- else }}
{{- .Values.database.external.host }}
{{- end }}
{{- end }}

{{- define "h8ber-mate.db.port" -}}
{{- if eq .Values.database.type "postgresql" }}5432{{ else }}{{ .Values.database.external.port }}{{ end }}
{{- end }}

{{- define "h8ber-mate.db.user" -}}
{{- if eq .Values.database.type "postgresql" }}
{{- .Values.database.postgresql.auth.username }}
{{- else }}
{{- .Values.database.external.username }}
{{- end }}
{{- end }}

{{- define "h8ber-mate.db.name" -}}
{{- if eq .Values.database.type "postgresql" }}
{{- .Values.database.postgresql.auth.database }}
{{- else }}
{{- .Values.database.external.database }}
{{- end }}
{{- end }}

{{/* Secret and key holding the PostgreSQL password. */}}
{{- define "h8ber-mate.db.passwordSecretName" -}}
{{- $cfg := ternary .Values.database.postgresql.auth .Values.database.external (eq .Values.database.type "postgresql") }}
{{- if $cfg.existingSecret }}
{{- $cfg.existingSecret }}
{{- else }}
{{- printf "%s-db" (include "h8ber-mate.fullname" .) }}
{{- end }}
{{- end }}

{{- define "h8ber-mate.db.passwordSecretKey" -}}
{{- $cfg := ternary .Values.database.postgresql.auth .Values.database.external (eq .Values.database.type "postgresql") }}
{{- if $cfg.existingSecret }}
{{- $cfg.existingSecretPasswordKey }}
{{- else }}
{{- print "password" }}
{{- end }}
{{- end }}

{{- define "h8ber-mate.storageClass" -}}
{{- if . }}
{{- if eq . "-" }}
storageClassName: ""
{{- else }}
storageClassName: {{ . | quote }}
{{- end }}
{{- end }}
{{- end }}

{{/* Fails the render on values the application cannot run with. */}}
{{- define "h8ber-mate.validate" -}}
{{- $type := .Values.database.type }}
{{- if not (has $type (list "sqlite" "postgresql" "externalPostgresql")) }}
{{- fail (printf "database.type must be sqlite, postgresql or externalPostgresql, not %q" $type) }}
{{- end }}
{{- if eq $type "externalPostgresql" }}
{{- if not .Values.database.external.host }}
{{- fail "database.external.host is required when database.type is externalPostgresql" }}
{{- end }}
{{- if and (not .Values.database.external.existingSecret) (not .Values.database.external.password) }}
{{- fail "database.external.password or database.external.existingSecret is required when database.type is externalPostgresql" }}
{{- end }}
{{- if contains "@" .Values.database.external.username }}
{{- fail "database.external.username must not contain \"@\"" }}
{{- end }}
{{- if contains "@" .Values.database.external.password }}
{{- fail "database.external.password must not contain \"@\"" }}
{{- end }}
{{- end }}
{{- if eq $type "postgresql" }}
{{- if contains "@" .Values.database.postgresql.auth.username }}
{{- fail "database.postgresql.auth.username must not contain \"@\"" }}
{{- end }}
{{- if contains "@" .Values.database.postgresql.auth.password }}
{{- fail "database.postgresql.auth.password must not contain \"@\"" }}
{{- end }}
{{- end }}
{{- end }}

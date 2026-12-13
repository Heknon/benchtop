{{/* vim: set filetype=mustache: */}}

{{/* ------------------------------------------------------------ naming */}}

{{/* Chart name. */}}
{{- define "benchtop.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/* Fully qualified app name, truncated to leave room for component suffixes. */}}
{{- define "benchtop.fullname" -}}
{{- if .Values.fullnameOverride }}
{{- .Values.fullnameOverride | trunc 40 | trimSuffix "-" }}
{{- else }}
{{- $name := default .Chart.Name .Values.nameOverride }}
{{- if contains $name .Release.Name }}
{{- .Release.Name | trunc 40 | trimSuffix "-" }}
{{- else }}
{{- printf "%s-%s" .Release.Name $name | trunc 40 | trimSuffix "-" }}
{{- end }}
{{- end }}
{{- end }}

{{/* Chart label value. */}}
{{- define "benchtop.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
Name of a component's resources.
Usage: include "benchtop.componentName" (dict "ctx" $ "component" "api")
*/}}
{{- define "benchtop.componentName" -}}
{{- printf "%s-%s" (include "benchtop.fullname" .ctx) .component | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/* ------------------------------------------------------------ labels */}}

{{/* Common labels. */}}
{{- define "benchtop.labels" -}}
helm.sh/chart: {{ include "benchtop.chart" . }}
{{ include "benchtop.selectorLabels" . }}
{{- if .Chart.AppVersion }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
{{- end }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
app.kubernetes.io/part-of: benchtop
{{- with .Values.commonLabels }}
{{ toYaml . }}
{{- end }}
{{- end }}

{{/* Selector labels. */}}
{{- define "benchtop.selectorLabels" -}}
app.kubernetes.io/name: {{ include "benchtop.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}

{{/*
Labels for one component.
Usage: include "benchtop.componentLabels" (dict "ctx" $ "component" "api")
*/}}
{{- define "benchtop.componentLabels" -}}
{{ include "benchtop.labels" .ctx }}
app.kubernetes.io/component: {{ .component }}
{{- end }}

{{/*
Selector labels for one component.
Usage: include "benchtop.componentSelectorLabels" (dict "ctx" $ "component" "api")
*/}}
{{- define "benchtop.componentSelectorLabels" -}}
{{ include "benchtop.selectorLabels" .ctx }}
app.kubernetes.io/component: {{ .component }}
{{- end }}

{{/*
Resource metadata for a component (name, labels, annotations).
Usage: include "benchtop.metadata" (dict "ctx" $ "component" "api" "annotations" (dict ...))
*/}}
{{- define "benchtop.metadata" -}}
name: {{ default (include "benchtop.componentName" .) .name }}
labels:
  {{- include "benchtop.componentLabels" . | nindent 2 }}
  {{- with .extraLabels }}
  {{- toYaml . | nindent 2 }}
  {{- end }}
{{- $ann := merge (dict) (default (dict) .annotations) (default (dict) .ctx.Values.commonAnnotations) }}
{{- with $ann }}
annotations:
  {{- toYaml . | nindent 2 }}
{{- end }}
{{- end }}

{{/* ------------------------------------------------------------ images */}}

{{/*
Image reference. global.imageRegistry overrides image.registry; a digest wins over a tag.
Usage: include "benchtop.image" (dict "image" .Values.image "global" .Values.global "defaultTag" .Chart.AppVersion)
*/}}
{{- define "benchtop.image" -}}
{{- $registry := .image.registry | default "" }}
{{- if and .global .global.imageRegistry }}
{{- $registry = .global.imageRegistry }}
{{- end }}
{{- $repo := .image.repository }}
{{- if $registry }}
{{- $repo = printf "%s/%s" (trimSuffix "/" $registry) .image.repository }}
{{- end }}
{{- if .image.digest }}
{{- printf "%s@%s" $repo .image.digest }}
{{- else }}
{{- printf "%s:%s" $repo (toString (.image.tag | default .defaultTag)) }}
{{- end }}
{{- end }}

{{/* imagePullSecrets for every pod (global + chart level). */}}
{{- define "benchtop.imagePullSecrets" -}}
{{- $secrets := concat (.Values.global.imagePullSecrets | default list) (.Values.imagePullSecrets | default list) | uniq }}
{{- with $secrets }}
imagePullSecrets:
  {{- toYaml . | nindent 2 }}
{{- end }}
{{- end }}

{{/* ServiceAccount name. */}}
{{- define "benchtop.serviceAccountName" -}}
{{- if .Values.serviceAccount.create }}
{{- default (include "benchtop.fullname" .) .Values.serviceAccount.name }}
{{- else }}
{{- default "default" .Values.serviceAccount.name }}
{{- end }}
{{- end }}

{{/*
Scheduling fields (nodeSelector, tolerations, affinity) of a values block.
Usage: include "benchtop.scheduling" .Values.api
*/}}
{{- define "benchtop.scheduling" -}}
{{- with .nodeSelector }}
nodeSelector:
  {{- toYaml . | nindent 2 }}
{{- end }}
{{- with .tolerations }}
tolerations:
  {{- toYaml . | nindent 2 }}
{{- end }}
{{- with .affinity }}
affinity:
  {{- toYaml . | nindent 2 }}
{{- end }}
{{- end }}

{{/*
volumeClaimTemplate storageClassName handling: "" = cluster default, "-" = none.
Usage: include "benchtop.storageClass" .persistence
*/}}
{{- define "benchtop.storageClass" -}}
{{- if .storageClass }}
{{- if eq "-" .storageClass }}
storageClassName: ""
{{- else }}
storageClassName: {{ .storageClass | quote }}
{{- end }}
{{- end }}
{{- end }}

{{/* ------------------------------------------------------------ backends */}}

{{/* Backend ids in a stable order. */}}
{{- define "benchtop.backendIds" -}}
victoriametrics,jaeger,victorialogs,elastic
{{- end }}

{{/* "true" when a built-in course is on: courses.builtIn, its own switch, and not in courses.disabled.
Usage: include "benchtop.courseOn" (dict "ctx" $ "id" "rabbitmq") */}}
{{- define "benchtop.courseOn" -}}
{{- $c := .ctx.Values.courses }}
{{- if and $c.builtIn (index $c .id).enabled (not (has .id ($c.disabled | default list))) }}true{{ end }}
{{- end }}

{{/* "true" when the observability course is on. */}}
{{- define "benchtop.otelOn" -}}
{{- include "benchtop.courseOn" (dict "ctx" . "id" "observability") }}
{{- end }}

{{/* "true" when the RabbitMQ course is on. */}}
{{- define "benchtop.rabbitOn" -}}
{{- include "benchtop.courseOn" (dict "ctx" . "id" "rabbitmq") }}
{{- end }}

{{/* "true" when the S3 course is on. */}}
{{- define "benchtop.s3On" -}}
{{- include "benchtop.courseOn" (dict "ctx" . "id" "s3") }}
{{- end }}

{{/* "true" when the Kafka course is on. */}}
{{- define "benchtop.kafkaOn" -}}
{{- include "benchtop.courseOn" (dict "ctx" . "id" "kafka") }}
{{- end }}

{{/* "true" when the Redis course is on. */}}
{{- define "benchtop.redisOn" -}}
{{- include "benchtop.courseOn" (dict "ctx" . "id" "redis") }}
{{- end }}

{{/* "true" when the Terraform course is on. */}}
{{- define "benchtop.tfOn" -}}
{{- include "benchtop.courseOn" (dict "ctx" . "id" "terraform") }}
{{- end }}

{{/* The Terraform course's apps domain: the value, else the cluster's ingress config. */}}
{{- define "benchtop.tfAppsDomain" -}}
{{- $d := .Values.courses.terraform.appsDomain }}
{{- if not $d }}
{{- $ing := lookup "config.openshift.io/v1" "Ingress" "" "cluster" }}
{{- if $ing }}{{ $d = $ing.spec.domain }}{{ end }}
{{- end }}
{{- if and (not $d) (.Capabilities.APIVersions.Has "config.openshift.io/v1") }}
{{- fail "courses.terraform.appsDomain: set it to the cluster's apps domain (oc get ingresses.config cluster -o jsonpath='{.spec.domain}')" }}
{{- end }}
{{- default "apps.example.invalid" $d }}
{{- end }}

{{/* Comma list of backend ids some enabled course uses: those are deployed or pointed at. */}}
{{- define "benchtop.enabledBackends" -}}
{{- $want := list }}
{{- if include "benchtop.otelOn" . }}{{ $want = concat $want (.Values.courses.observability.backends | default list) }}{{ end }}
{{- if include "benchtop.rabbitOn" . }}{{ $want = concat $want (.Values.courses.rabbitmq.backends | default list) }}{{ end }}
{{- if include "benchtop.s3On" . }}{{ $want = concat $want (.Values.courses.s3.backends | default list) }}{{ end }}
{{- if include "benchtop.kafkaOn" . }}{{ $want = concat $want (.Values.courses.kafka.backends | default list) }}{{ end }}
{{- if include "benchtop.redisOn" . }}{{ $want = concat $want (.Values.courses.redis.backends | default list) }}{{ end }}
{{- $want = concat $want (.Values.courses.extra.backends | default list) }}
{{- $out := list }}
{{- range $id := splitList "," (include "benchtop.backendIds" .) }}
{{- if has $id $want }}
{{- $out = append $out $id }}
{{- end }}
{{- end }}
{{- join "," $out }}
{{- end }}

{{/* "true" when a backend is in use. Usage: include "benchtop.backendOn" (dict "ctx" $ "id" "jaeger") */}}
{{- define "benchtop.backendOn" -}}
{{- if has .id (splitList "," (include "benchtop.enabledBackends" .ctx)) }}true{{ end }}
{{- end }}

{{/*
"true" when a backend is in use and bundled.
Usage: include "benchtop.bundled" (dict "ctx" $ "id" "jaeger")
*/}}
{{- define "benchtop.bundled" -}}
{{- $b := index .ctx.Values.backends .id }}
{{- if and (include "benchtop.backendOn" .) (eq $b.mode "bundled") }}true{{ end }}
{{- end }}

{{/*
"true" when a backend is in use in external mode.
*/}}
{{- define "benchtop.external" -}}
{{- $b := index .ctx.Values.backends .id }}
{{- if and (include "benchtop.backendOn" .) (eq $b.mode "external") }}true{{ end }}
{{- end }}

{{/* "true" when the bundled Grafana is deployed. */}}
{{- define "benchtop.grafanaBundled" -}}
{{- if and (include "benchtop.bundled" (dict "ctx" . "id" "victoriametrics")) .Values.backends.victoriametrics.grafana.enabled }}true{{ end }}
{{- end }}

{{/* In-cluster VictoriaLogs URL (bundled service or external.url), no trailing slash. */}}
{{- define "benchtop.victorialogsUrl" -}}
{{- $vl := .Values.backends.victorialogs }}
{{- if eq $vl.mode "bundled" }}
{{- include "benchtop.svcUrl" (dict "ctx" . "component" "victorialogs" "port" 9428) }}
{{- else }}
{{- $vl.external.url | trimSuffix "/" }}
{{- end }}
{{- end }}

{{/* Elastic image tag default. */}}
{{- define "benchtop.elasticImage" -}}
{{- include "benchtop.image" (dict "image" .image "global" .ctx.Values.global "defaultTag" .ctx.Values.backends.elastic.version) }}
{{- end }}

{{/* ------------------------------------------------------------ collector config */}}

{{/* Collector config file names in load order (base, enabled backends, extra). */}}
{{- define "benchtop.collectorConfigFiles" -}}
{{- $files := list "base.yaml" }}
{{- range $id := splitList "," (include "benchtop.enabledBackends" .) }}
{{- if and $id ($.Files.Get (printf "files/collector/%s.yaml" $id)) }}
{{- $files = append $files (printf "%s.yaml" $id) }}
{{- end }}
{{- end }}
{{- if .Values.collector.extraConfig }}
{{- $files = append $files "extra.yaml" }}
{{- end }}
{{- join "," $files }}
{{- end }}

{{/* Where the collector config is mounted in the Collector pod. */}}
{{- define "benchtop.collectorConfDir" -}}/conf{{- end }}
{{/* Where the same config is mounted (read-only) in the API pod, for the pipeline view. */}}
{{- define "benchtop.apiCollectorConfDir" -}}/etc/benchtop/collector{{- end }}

{{/* ------------------------------------------------------------ URLs */}}

{{/*
In-cluster URL of a component service.
Usage: include "benchtop.svcUrl" (dict "ctx" $ "component" "api" "port" 8000)
*/}}
{{- define "benchtop.svcUrl" -}}
{{- printf "http://%s:%v" (include "benchtop.componentName" .) .port }}
{{- end }}

{{/*
Browser URL for a UI: explicit override, else the Ingress host (https if listed in tls), else localhost:<port>.
Usage: include "benchtop.publicUrl" (dict "ctx" $ "override" "..." "host" "grafana" "port" 3000)
*/}}
{{- define "benchtop.publicUrl" -}}
{{- $ing := .ctx.Values.ingress }}
{{- $host := index $ing.hosts .host | default "" }}
{{- $br := .ctx.Values.backendRoutes }}
{{- $rhost := index ($br.hosts | default dict) .host | default "" }}
{{- if .override }}
{{- .override | trimSuffix "/" }}
{{- else if and $ing.enabled $host }}
{{- $scheme := "http" }}
{{- range $ing.tls }}
{{- if has $host (.hosts | default list) }}
{{- $scheme = "https" }}
{{- end }}
{{- end }}
{{- printf "%s://%s" $scheme $host }}
{{- else if and $br.enabled (has .host ($br.expose | default list)) $rhost }}
{{- printf "https://%s" $rhost }}
{{- else }}
{{- printf "http://localhost:%v" .port }}
{{- end }}
{{- end }}

{{/* Shop service URL. Usage: include "benchtop.shopUrl" (dict "ctx" $ "name" "storefront") */}}
{{- define "benchtop.shopUrl" -}}
{{- include "benchtop.svcUrl" (dict "ctx" .ctx "component" .name "port" 8080) }}
{{- end }}

{{/* host:port part of a URL ("https://a.b:443/x" -> "a.b:443"). */}}
{{- define "benchtop.hostPort" -}}
{{- $u := urlParse . }}
{{- $u.host }}
{{- end }}

{{/* ------------------------------------------------------------ env */}}

{{/* SHOP_*_URL env vars. */}}
{{- define "benchtop.shopUrlEnv" -}}
{{- range .Values.courses.observability.scenario.services }}
- name: {{ printf "SHOP_%s_URL" (.name | upper | replace "-" "_") }}
  value: {{ include "benchtop.shopUrl" (dict "ctx" $ "name" .name) | quote }}
{{- end }}
{{- end }}

{{/* Backend adapter env vars for the API container (the settings blocks of each backend plugin.yaml). */}}
{{- define "benchtop.backendLabEnv" -}}
{{- $vm := .Values.backends.victoriametrics }}
{{- if include "benchtop.backendOn" (dict "ctx" $ "id" "victoriametrics") }}
{{- if eq $vm.mode "bundled" }}
{{- $vmUrl := include "benchtop.svcUrl" (dict "ctx" $ "component" "victoriametrics" "port" 8428) }}
- name: VICTORIAMETRICS_URL
  value: {{ $vmUrl | quote }}
- name: VICTORIAMETRICS_PUBLIC_URL
  value: {{ $vm.publicUrl | default "http://localhost:8428" | trimSuffix "/" | quote }}
{{- else }}
- name: VICTORIAMETRICS_URL
  value: {{ $vm.external.url | trimSuffix "/" | quote }}
- name: VICTORIAMETRICS_PUBLIC_URL
  value: {{ $vm.external.publicUrl | default $vm.external.url | trimSuffix "/" | quote }}
{{- end }}
{{- if include "benchtop.grafanaBundled" . }}
- name: GRAFANA_URL
  value: {{ include "benchtop.svcUrl" (dict "ctx" $ "component" "grafana" "port" 3000) | quote }}
- name: GRAFANA_PUBLIC_URL
  value: {{ include "benchtop.publicUrl" (dict "ctx" $ "override" $vm.grafana.publicUrl "host" "grafana" "port" 3000) | quote }}
- name: GRAFANA_DATASOURCE_UID
  value: victoriametrics
{{- else if $vm.external.grafanaUrl }}
- name: GRAFANA_URL
  value: {{ $vm.external.grafanaUrl | trimSuffix "/" | quote }}
- name: GRAFANA_PUBLIC_URL
  value: {{ $vm.external.grafanaPublicUrl | default $vm.external.grafanaUrl | trimSuffix "/" | quote }}
- name: GRAFANA_DATASOURCE_UID
  value: {{ $vm.external.grafanaDatasourceUid | default "victoriametrics" | quote }}
{{- end }}
{{- if $vm.external.grafanaToken.existingSecret }}
- name: GRAFANA_TOKEN
  valueFrom:
    secretKeyRef:
      name: {{ $vm.external.grafanaToken.existingSecret }}
      key: {{ $vm.external.grafanaToken.key }}
{{- end }}
{{- end }}
{{- $j := .Values.backends.jaeger }}
{{- if include "benchtop.backendOn" (dict "ctx" $ "id" "jaeger") }}
{{- if eq $j.mode "bundled" }}
- name: JAEGER_URL
  value: {{ include "benchtop.svcUrl" (dict "ctx" $ "component" "jaeger" "port" 16686) | quote }}
- name: JAEGER_PUBLIC_URL
  value: {{ include "benchtop.publicUrl" (dict "ctx" $ "override" $j.publicUrl "host" "jaeger" "port" 16686) | quote }}
{{- else }}
- name: JAEGER_URL
  value: {{ $j.external.url | trimSuffix "/" | quote }}
- name: JAEGER_PUBLIC_URL
  value: {{ $j.external.publicUrl | default $j.external.url | trimSuffix "/" | quote }}
{{- end }}
{{- end }}
{{- $vl := .Values.backends.victorialogs }}
{{- if include "benchtop.backendOn" (dict "ctx" $ "id" "victorialogs") }}
- name: VICTORIALOGS_URL
  value: {{ include "benchtop.victorialogsUrl" . | quote }}
- name: VICTORIALOGS_PUBLIC_URL
{{- if eq $vl.mode "bundled" }}
  value: {{ include "benchtop.publicUrl" (dict "ctx" $ "override" $vl.publicUrl "host" "victorialogs" "port" 9428) | quote }}
{{- else }}
  value: {{ $vl.external.publicUrl | default $vl.external.url | trimSuffix "/" | quote }}
{{- end }}
{{- end }}
{{- $e := .Values.backends.elastic }}
{{- if include "benchtop.backendOn" (dict "ctx" $ "id" "elastic") }}
{{- if eq $e.mode "bundled" }}
- name: ELASTICSEARCH_URL
  value: {{ include "benchtop.svcUrl" (dict "ctx" $ "component" "elasticsearch" "port" 9200) | quote }}
- name: KIBANA_URL
  value: {{ include "benchtop.svcUrl" (dict "ctx" $ "component" "kibana" "port" 5601) | quote }}
- name: KIBANA_PUBLIC_URL
  value: {{ include "benchtop.publicUrl" (dict "ctx" $ "override" $e.kibana.publicUrl "host" "kibana" "port" 5601) | quote }}
- name: ELASTIC_APM_SERVER_URL
  value: {{ include "benchtop.svcUrl" (dict "ctx" $ "component" "apm-server" "port" 8200) | quote }}
{{- else }}
- name: ELASTICSEARCH_URL
  value: {{ $e.external.elasticsearchUrl | trimSuffix "/" | quote }}
- name: KIBANA_URL
  value: {{ $e.external.kibanaUrl | trimSuffix "/" | quote }}
- name: KIBANA_PUBLIC_URL
  value: {{ $e.external.kibanaPublicUrl | default $e.external.kibanaUrl | trimSuffix "/" | quote }}
- name: ELASTIC_APM_SERVER_URL
  value: {{ $e.external.apmServerUrl | trimSuffix "/" | quote }}
{{- if $e.external.apiKey.existingSecret }}
- name: ELASTICSEARCH_API_KEY
  valueFrom:
    secretKeyRef:
      name: {{ $e.external.apiKey.existingSecret }}
      key: {{ $e.external.apiKey.key }}
{{- end }}
{{- end }}
{{- end }}
{{- end }}

{{/* Env vars that fill the ${env:...} placeholders of the shipped Collector configs. */}}
{{- define "benchtop.collectorEnv" -}}
- name: BENCHTOP_TAP_URL
  value: {{ printf "%s/tap" (include "benchtop.svcUrl" (dict "ctx" $ "component" "api" "port" .Values.api.service.port)) | quote }}
{{- $vm := .Values.backends.victoriametrics }}
{{- if include "benchtop.backendOn" (dict "ctx" $ "id" "victoriametrics") }}
- name: VICTORIAMETRICS_OTLP_URL
{{- if eq $vm.mode "bundled" }}
  value: {{ printf "%s/opentelemetry/v1/metrics" (include "benchtop.svcUrl" (dict "ctx" $ "component" "victoriametrics" "port" 8428)) | quote }}
{{- else }}
  value: {{ $vm.external.otlpUrl | default (printf "%s/opentelemetry/v1/metrics" ($vm.external.url | trimSuffix "/")) | quote }}
{{- end }}
{{- end }}
{{- $j := .Values.backends.jaeger }}
{{- if include "benchtop.backendOn" (dict "ctx" $ "id" "jaeger") }}
- name: JAEGER_OTLP_ENDPOINT
{{- if eq $j.mode "bundled" }}
  value: {{ printf "%s:4317" (include "benchtop.componentName" (dict "ctx" $ "component" "jaeger")) | quote }}
{{- else }}
  value: {{ $j.external.otlpEndpoint | quote }}
{{- end }}
{{- end }}
{{- $vl := .Values.backends.victorialogs }}
{{- if include "benchtop.backendOn" (dict "ctx" $ "id" "victorialogs") }}
- name: VICTORIALOGS_OTLP_URL
{{- if eq $vl.mode "bundled" }}
  value: {{ printf "%s/insert/opentelemetry/v1/logs" (include "benchtop.victorialogsUrl" .) | quote }}
{{- else }}
  value: {{ $vl.external.otlpUrl | default (printf "%s/insert/opentelemetry/v1/logs" (include "benchtop.victorialogsUrl" .)) | quote }}
{{- end }}
{{- end }}
{{- $e := .Values.backends.elastic }}
{{- if include "benchtop.backendOn" (dict "ctx" $ "id" "elastic") }}
- name: ELASTIC_APM_OTLP_ENDPOINT
{{- if eq $e.mode "bundled" }}
  value: {{ printf "%s:8200" (include "benchtop.componentName" (dict "ctx" $ "component" "apm-server")) | quote }}
{{- else }}
  value: {{ $e.external.apmOtlpEndpoint | default (include "benchtop.hostPort" $e.external.apmServerUrl) | quote }}
{{- if $e.external.apmAuthHeader.existingSecret }}
- name: ELASTIC_APM_AUTH_HEADER
  valueFrom:
    secretKeyRef:
      name: {{ $e.external.apmAuthHeader.existingSecret }}
      key: {{ $e.external.apmAuthHeader.key }}
{{- end }}
{{- end }}
{{- end }}
{{- end }}

{{/* ------------------------------------------------------------ validation */}}

{{- define "benchtop.validate" -}}
{{- $vm := .Values.backends.victoriametrics }}
{{- if and (include "benchtop.backendOn" (dict "ctx" $ "id" "victoriametrics")) (eq $vm.mode "external") (not $vm.external.url) }}
{{- fail "backends.victoriametrics.mode=external needs backends.victoriametrics.external.url" }}
{{- end }}
{{- $j := .Values.backends.jaeger }}
{{- if and (include "benchtop.backendOn" (dict "ctx" $ "id" "jaeger")) (eq $j.mode "external") (or (not $j.external.url) (not $j.external.otlpEndpoint)) }}
{{- fail "backends.jaeger.mode=external needs backends.jaeger.external.url and backends.jaeger.external.otlpEndpoint" }}
{{- end }}
{{- $vl := .Values.backends.victorialogs }}
{{- if and (include "benchtop.backendOn" (dict "ctx" $ "id" "victorialogs")) (eq $vl.mode "external") (not $vl.external.url) }}
{{- fail "backends.victorialogs.mode=external needs backends.victorialogs.external.url" }}
{{- end }}
{{- $e := .Values.backends.elastic }}
{{- if and (include "benchtop.backendOn" (dict "ctx" $ "id" "elastic")) (eq $e.mode "external") (or (not $e.external.elasticsearchUrl) (not $e.external.kibanaUrl) (not $e.external.apmServerUrl)) }}
{{- fail "backends.elastic.mode=external needs backends.elastic.external.elasticsearchUrl, kibanaUrl and apmServerUrl" }}
{{- end }}
{{- range $c := list "observability" "rabbitmq" }}
{{- range (index $.Values.courses $c).backends }}
{{- if not (has . (splitList "," (include "benchtop.backendIds" $))) }}
{{- fail (printf "courses.%s.backends: unknown backend %q (one of %s)" $c . (include "benchtop.backendIds" $)) }}
{{- end }}
{{- end }}
{{- end }}
{{- $reserved := list "api" "runner" "controller" "collector" "victoriametrics" "grafana" "jaeger" "victorialogs" "elasticsearch" "kibana" "apm-server" "postgres" "admin" "ldap" "rabbitmq" "rmq1" "rmq2" "rmq3" "kafka1" "kafka2" "kafka3" "kafka-ctl1" "kafka-ctl2" "kafka-ctl3" }}
{{- $names := list }}
{{- range concat .Values.courses.observability.scenario.services .Values.courses.rabbitmq.pipeline.services }}
{{- if not .name }}{{ fail "every scenario/pipeline service entry needs a name" }}{{ end }}
{{- if has .name $reserved }}
{{- fail (printf "scenario service name %q clashes with a chart component" .name) }}
{{- end }}
{{- $names = append $names .name }}
{{- end }}
{{- if ne (len $names) (len (uniq $names)) }}
{{- fail "scenario and pipeline service names must be unique" }}
{{- end }}
{{- if gt (int .Values.api.replicaCount) 1 }}
{{- fail "api.replicaCount must be 1: run state and the game-day board live in memory" }}
{{- end }}
{{- $a := .Values.api.auth }}
{{- if not (has $a.mode (list "auto" "open" "accounts" "ldap")) }}
{{- fail "api.auth.mode must be auto, open, accounts or ldap" }}
{{- end }}
{{- if and (eq $a.mode "ldap") (or (not .Values.api.ldap.url) (not .Values.api.ldap.userBase)) }}
{{- fail "api.auth.mode=ldap needs api.ldap.url and api.ldap.userBase" }}
{{- end }}
{{- end }}

{{/* ------------------------------------------------------------ Benchtop */}}

{{/* BENCHTOP_COURSES: the explicit allow-list, else empty (every course found). */}}
{{- define "benchtop.coursesList" -}}
{{- join "," (.Values.courses.enabled | default list) }}
{{- end }}

{{/* BENCHTOP_COURSES_DISABLED: courses.disabled, every built-in course when
courses.builtIn is false, and each built-in live course switched off. Your own
courses are served unless listed here, so switching built-ins off never hides them. */}}
{{- define "benchtop.coursesDisabled" -}}
{{- $c := .Values.courses }}
{{- $out := $c.disabled | default list }}
{{- if not $c.builtIn }}{{ $out = append $out "builtin" }}{{ end }}
{{- range $id := list "observability" "rabbitmq" "terraform" "s3" "kafka" "redis" }}
{{- if and $c.builtIn (not (index $c $id).enabled) }}{{ $out = append $out $id }}{{ end }}
{{- end }}
{{- join "," (uniq $out) }}
{{- end }}

{{/* BENCHTOP_COURSES_DIR: the image's courses, then the team's folder when mounted. */}}
{{- define "benchtop.coursesDir" -}}
{{- $dirs := list .Values.image.coursesDir }}
{{- $x := .Values.courses.extra }}
{{- if or $x.volume $x.inImage }}{{ $dirs = append $dirs $x.mountPath }}{{ end }}
{{- join ":" $dirs }}
{{- end }}

{{/* In-cluster URL of the API. */}}
{{- define "benchtop.apiUrl" -}}
{{- include "benchtop.svcUrl" (dict "ctx" . "component" "api" "port" .Values.api.service.port) }}
{{- end }}

{{/* In-cluster URL of the RabbitMQ controller. */}}
{{- define "benchtop.controllerUrl" -}}
{{- include "benchtop.svcUrl" (dict "ctx" . "component" "controller" "port" .Values.controller.service.port) }}
{{- end }}

{{/* Value of the benchtop.dev/instance label the controller selects on. */}}
{{- define "benchtop.instance" -}}
{{- include "benchtop.fullname" . }}
{{- end }}

{{/* Secret and key holding the Erlang cookie. */}}
{{- define "benchtop.cookieSecretName" -}}
{{- .Values.rabbitmq.erlangCookie.existingSecret | default (include "benchtop.componentName" (dict "ctx" . "component" "rabbitmq")) }}
{{- end }}
{{- define "benchtop.cookieSecretKey" -}}
{{- if .Values.rabbitmq.erlangCookie.existingSecret }}{{ .Values.rabbitmq.erlangCookie.existingSecretKey }}{{ else }}cookie{{ end }}
{{- end }}

{{/* Prefix the controller puts before the RabbitMQ images it starts (sandboxes, upgrades), e.g.
"mirror.example.com/library/". Defaults to "<global.imageRegistry>/library/". */}}
{{- define "benchtop.rabbitImagePrefix" -}}
{{- if .Values.rabbitmq.imagePrefix }}
{{- .Values.rabbitmq.imagePrefix }}
{{- else if .Values.global.imageRegistry }}
{{- printf "%s/library/" (trimSuffix "/" .Values.global.imageRegistry) }}
{{- end }}
{{- end }}

{{/* RabbitMQ node memory for total_memory_available_override_value (1Gi -> 1GB, 768Mi -> 768MB). */}}
{{- define "benchtop.rabbitMemory" -}}
{{- $m := toString .Values.rabbitmq.memory }}
{{- if hasSuffix "Gi" $m }}{{ trimSuffix "Gi" $m }}GB
{{- else if hasSuffix "Mi" $m }}{{ trimSuffix "Mi" $m }}MB
{{- else }}{{ $m }}{{ end }}
{{- end }}

{{/* Egress rule allowing DNS (53 and OpenShift's 5353). */}}
{{- define "benchtop.dnsEgress" -}}
- ports:
    - port: 53
      protocol: UDP
    - port: 53
      protocol: TCP
    - port: 5353
      protocol: UDP
    - port: 5353
      protocol: TCP
  {{- with .Values.dnsTo }}
  to:
    {{- toYaml . | nindent 4 }}
  {{- end }}
{{- end }}

{{/* Secret holding the Kafka course's admin password. */}}
{{- define "benchtop.kafkaSecretName" -}}
{{- include "benchtop.componentName" (dict "ctx" . "component" "kafka") }}
{{- end }}

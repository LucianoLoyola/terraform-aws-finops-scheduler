# Rendered by `terragrunt scaffold` from .boilerplate/boilerplate.yml.
# Consumes the AWS-FinOps-Scheduler module and maps the prompted inputs.

terraform {
  # Point at a published module version, e.g.
  # source = "github.com/<org>/terraform-aws-finops-scheduler//?ref=v1.0.0"
  source = "${dirname(get_terragrunt_dir())}"
}

inputs = {
  domain_name           = "{{ .domain_name }}"
  vpc_id                = "{{ .vpc_id }}"
  subnet_ids            = [{{ range $i, $s := .subnet_ids }}{{ if $i }}, {{ end }}"{{ $s }}"{{ end }}]
  hosted_zone_id        = "{{ .hosted_zone_id }}"
  history_ttl_days      = {{ .history_ttl_days }}
  enable_bastion_access = {{ .enable_bastion_access }}
  region                = "{{ .region }}"
}

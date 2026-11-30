# Changelog

## 1.0.0 (2026-11-30)


### Features

* **backend:** GET /api/instances and GET /api/history list endpoints (Task 11.1) ([7c0fb33](https://github.com/LucianoLoyola/terraform-aws-finops-scheduler/commit/7c0fb33fecf9113ae887fe4835c6b236719971a1))
* **backend:** rules CRUD endpoints /api/rules with schedule provisioning (Task 8.11-8.12) ([4c24b07](https://github.com/LucianoLoyola/terraform-aws-finops-scheduler/commit/4c24b0748ca4132df48629534f08ee385a577195))
* **backend:** scheduled-execution handler execute_rule (Task 8.13) ([da97a78](https://github.com/LucianoLoyola/terraform-aws-finops-scheduler/commit/da97a7822c454057546b06c33449e74efc753dcf))
* **backend:** spec + backend core through scheduler service (Tasks 1-8.10) ([4295a99](https://github.com/LucianoLoyola/terraform-aws-finops-scheduler/commit/4295a995907b447a1bec23b2ca181d9007094aec))
* build script, SPA serving, README, smoke tests (Task 17) ([de96564](https://github.com/LucianoLoyola/terraform-aws-finops-scheduler/commit/de96564d889d15e892e5b58b020be00524e21a7d))
* **frontend:** React 19 + Vite 8 SPA (Task 11) ([a56a9eb](https://github.com/LucianoLoyola/terraform-aws-finops-scheduler/commit/a56a9eb87d9956516bb19a22a0448e4bc714544b))
* **iac:** add enable_secret_resource_policy toggle ([8a4d6f9](https://github.com/LucianoLoyola/terraform-aws-finops-scheduler/commit/8a4d6f918a3b2127a417bccd14e53a53037a6a2a))
* **iac:** Terraform module + Terragrunt scaffold (Tasks 12-15) ([9a6cbd6](https://github.com/LucianoLoyola/terraform-aws-finops-scheduler/commit/9a6cbd639461d8ddd091d57320df63fc4ae2cd80))
* **ui:** add home page, roadmap entries and version badge ([dbc03ef](https://github.com/LucianoLoyola/terraform-aws-finops-scheduler/commit/dbc03ef6c1d9b8b1144b0c3c599a5eabd72ba548))


### Bug Fixes

* **auth:** issue limited-scope reset token to break must_reset bootstrap deadlock ([7b1baf9](https://github.com/LucianoLoyola/terraform-aws-finops-scheduler/commit/7b1baf944e4bcf438f2796d74c2d819d69c2513a))
* **backend:** unblock first login, register EC2 provider in fresh Lambdas, log 500s ([12cdfc5](https://github.com/LucianoLoyola/terraform-aws-finops-scheduler/commit/12cdfc5f8c854872bc5ad615aac163b9fb2ba99a))

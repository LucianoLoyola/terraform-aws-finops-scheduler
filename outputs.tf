###############################################################################
# Module outputs.
###############################################################################

output "api_invoke_url" {
  description = "Default invoke URL of the PRIVATE REST API stage (reachable only via the VPC endpoint)."
  value       = aws_api_gateway_stage.this.invoke_url
}

output "custom_domain_name" {
  description = "Private custom domain name serving the scheduler UI/API."
  value       = aws_api_gateway_domain_name.this.domain_name
}

output "custom_domain_regional_domain_name" {
  description = "Regional endpoint hostname backing the private custom domain."
  value       = aws_api_gateway_domain_name.this.regional_domain_name
}

output "rest_api_id" {
  description = "Identifier of the PRIVATE API Gateway REST API."
  value       = aws_api_gateway_rest_api.this.id
}

output "vpc_endpoint_id" {
  description = "Identifier of the execute-api VPC interface endpoint."
  value       = aws_vpc_endpoint.execute_api.id
}

output "secret_arn" {
  description = "ARN of the Auth_Secret storing operator credentials and the JWT signing key."
  value       = aws_secretsmanager_secret.auth.arn
}

output "scheduler_group_name" {
  description = "Name of the EventBridge Scheduler group holding per-rule schedules."
  value       = aws_scheduler_schedule_group.this.name
}

output "scheduler_role_arn" {
  description = "ARN of the role EventBridge Scheduler assumes to invoke the Lambda."
  value       = aws_iam_role.scheduler.arn
}

output "lambda_function_arn" {
  description = "ARN of the Compute_Lambda."
  value       = aws_lambda_function.app.arn
}

output "lambda_function_name" {
  description = "Name of the Compute_Lambda."
  value       = aws_lambda_function.app.function_name
}

output "dynamodb_table_names" {
  description = "Names of the rules, history, and config DynamoDB tables."
  value = {
    rules   = aws_dynamodb_table.rules.name
    history = aws_dynamodb_table.history.name
    config  = aws_dynamodb_table.config.name
  }
}

output "bastion_instance_id" {
  description = "Instance identifier of the optional SSM bastion, or null when disabled."
  value       = var.enable_bastion_access ? aws_instance.bastion[0].id : null
}

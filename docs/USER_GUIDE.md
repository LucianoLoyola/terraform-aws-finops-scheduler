# User guide

How to operate AWS-FinOps-Scheduler from its web UI once the module is
deployed (see the [Setup runbook](./RUNBOOK.md) for deployment).

All screenshots below come from a real deployment in an AWS account, managing a
real `t4g.nano` instance.

![Demo](./images/demo.gif)

## 1. First login and forced password change

Terraform generates the initial operator password and stores it in Secrets
Manager with `must_reset = true`. Read it once:

```bash
aws secretsmanager get-secret-value --secret-id <name_prefix>-auth \
  --query SecretString --output text | jq -r .initial_password
```

Sign in as `ops` with that password.

![Login](./images/login.png)

The app never turns the generated password into a working session: the
backend answers `403 password_reset_required` together with a short-lived token
that is **only** valid to change the password. Pick a new one (at least 12
characters, with at least one letter and one digit).

![Forced password change](./images/forced-password-change.png)

Then sign in again with the new password. Five failed attempts within the
lockout window temporarily block further logins.

## 2. Home

The landing page summarizes what the tool does, the running version, and the
latest changes (bottom-right). The navigation bar shows **ECS, EKS, RDS and
Beanstalk greyed out**: they are on the [roadmap](../README.md#roadmap) and not
available yet.

![Home](./images/home.png)

## 3. Instances: inventory and manual actions

**Inventory** lists the EC2 instances in the account and region with their
state, type and tags.

**Manual action** starts or stops every instance that matches *all* the tag
pairs you enter (for example `Environment=dev`). The action runs immediately
and is recorded in History with `trigger = manual`.

![Instances](./images/instances.png)

> Tip: tag the instances you want the scheduler to manage with a dedicated
> key (this guide uses `finops-schedule=office-hours`) instead of reusing a
> broad tag such as `Environment`.

## 4. Rules: recurring schedules

A rule = **action** (`start` / `stop`) + **tag selector** + **schedule**. Each
rule becomes one EventBridge Scheduler schedule that invokes the Lambda at the
right time; the Lambda then resolves the matching instances *at execution
time*, so newly tagged instances are picked up automatically.

Click **New rule** and fill in:

| Field | Notes |
|---|---|
| Name | Free text, shown in the rules table. |
| Action | `Start` or `Stop`. |
| Tag selector | One or more `key = value` pairs; all must match. |
| Mode | **Preset schedule** or **Custom cron** (EventBridge cron syntax, e.g. `0 20 ? * MON-FRI *`). |
| Preset | Every day · Weekdays (Mon–Fri) · Specific days of week · Specific days of month. |
| Time | `HH:MM`, interpreted in the selected timezone. |
| Timezone | Any IANA timezone (daylight saving handled by EventBridge Scheduler). |
| Exception dates | Dates on which the rule is skipped (holidays, release days…). |
| Enabled | Disabled rules keep their definition but do not run. |

![Weekdays preset](./images/rule-weekdays-preset.png)

A typical "office hours" setup is two rules on the same tag selector:

- `stop` — Weekdays at 20:00
- `start` — Weekdays at 08:00

…plus exception dates for holidays.

![New rule](./images/rule-new.png)

Saved rules appear under **Existing rules**, with their target tags,
schedule, timezone and status. Edit or delete them from there; deleting a rule
also deletes its EventBridge schedule.

![Rules](./images/rules.png)

When the schedule fires, the instances change state without anyone touching
them:

![Instance stopped by a schedule](./images/instances-stopped-by-schedule.png)

## 5. History: audit trail

Every execution, scheduled or manual, is recorded with time, trigger
(`scheduled` / `manual`), action, actor (`scheduler` or the operator) and the
per-instance result. Records expire automatically after `history_ttl_days`
(DynamoDB TTL).

![History](./images/history.png)

## Good practices

- Start with a single non-critical instance and a schedule a few minutes
  ahead to confirm the setup end to end.
- Stopping an instance does not delete it or its EBS volumes, but it erases
  instance store data ([Stop and start Amazon EC2 instances](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/Stop_Start.html)).
  Do not schedule instances that keep state only on instance store. Check
  [EBS pricing](https://aws.amazon.com/ebs/pricing/) for what keeps billing
  while an instance is stopped.
- Do not tag instances that must never be stopped (production databases,
  stateful single nodes) with the scheduler tag.

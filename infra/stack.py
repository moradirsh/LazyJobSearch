"""Everything that runs in AWS."""
from aws_cdk import Duration, Stack, TimeZone
from aws_cdk import aws_budgets as budgets
from aws_cdk import aws_cloudwatch as cloudwatch
from aws_cdk import aws_cloudwatch_actions as actions
from aws_cdk import aws_dynamodb as dynamodb
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_logs as logs
from aws_cdk import aws_scheduler as scheduler
from aws_cdk import aws_scheduler_targets as targets
from aws_cdk import aws_ses as ses
from aws_cdk import aws_sns as sns
from aws_cdk import aws_sns_subscriptions as subscriptions


# An encrypted setting that you create yourself, so the key is never in this code.
CLAUDE_KEY_NAME = "/job-digest/claude-api-key"


class JobDigestStack(Stack):
    def __init__(self, scope, id, *, cfg, package: str, page_code: str, **kwargs):
        super().__init__(scope, id, **kwargs)

        # Kept if the stack is deleted, so a redeploy cannot forget sent jobs.
        table = dynamodb.Table(
            self, "Jobs",
            partition_key=dynamodb.Attribute(
                name="job_id", type=dynamodb.AttributeType.STRING),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
        )

        # The jobs page. Public, so it gets its own function with only its own code:
        # no settings, no email access and no Claude key.
        page = lambda_.Function(
            self, "Page",
            runtime=lambda_.Runtime.PYTHON_3_13,
            handler="page.handler",
            code=lambda_.Code.from_asset(page_code, exclude=["__pycache__"]),
            memory_size=512,
            timeout=Duration.seconds(10),
            environment={"TABLE_NAME": table.table_name},
            log_group=logs.LogGroup(
                self, "PageLogs", retention=logs.RetentionDays.THREE_MONTHS),
        )
        # It can open only the records the page is made of, and change only the days.
        for action, keys in (("dynamodb:GetItem", ["page", "day:*"]),
                             ("dynamodb:UpdateItem", ["day:*"])):
            page.add_to_role_policy(iam.PolicyStatement(
                actions=[action], resources=[table.table_arn],
                conditions={"ForAllValues:StringLike": {"dynamodb:LeadingKeys": keys}}))
        page_url = page.add_function_url(auth_type=lambda_.FunctionUrlAuthType.NONE)

        function = lambda_.Function(
            self, "Digest",
            runtime=lambda_.Runtime.PYTHON_3_13,
            handler="main.handler",
            code=lambda_.Code.from_asset(package),
            memory_size=2048,  # 1024 ran out while reading the job boards
            timeout=Duration.minutes(10),  # boards take up to 100 seconds, Claude and pages 75 each
            retry_attempts=0,  # the code retries the download; the alarm covers the rest
            environment={"TABLE_NAME": table.table_name, "CLAUDE_KEY_NAME": CLAUDE_KEY_NAME,
                         "PAGE_URL": page_url.url},
            log_group=logs.LogGroup(
                self, "Logs", retention=logs.RetentionDays.THREE_MONTHS),
        )

        # Least privilege: only the calls the code makes, on only these resources.
        table.grant(function, "dynamodb:Scan", "dynamodb:PutItem",
                    "dynamodb:UpdateItem")
        function.add_to_role_policy(iam.PolicyStatement(
            actions=["ssm:GetParameter"],
            resources=[self.format_arn(service="ssm", resource="parameter",
                                       resource_name=CLAUDE_KEY_NAME.lstrip("/"))],
        ))
        # While SES is in sandbox mode it also checks permission on the recipient.
        addresses = sorted({cfg.sender, cfg.recipient})
        for number, address in enumerate(addresses):
            ses.EmailIdentity(self, f"Address{number}",
                              identity=ses.Identity.email(address))
        function.add_to_role_policy(iam.PolicyStatement(
            actions=["ses:SendEmail"],
            resources=[self.format_arn(service="ses", resource="identity", resource_name=a)
                       for a in addresses],
        ))

        scheduler.Schedule(
            self, "Daily",
            schedule=scheduler.ScheduleExpression.cron(
                hour=str(cfg.send_hour), minute=str(cfg.send_minute),
                time_zone=TimeZone.AMERICA_LOS_ANGELES),
            target=targets.LambdaInvoke(function),
        )

        self._add_alarms(function, cfg.recipient)
        self._add_budget(cfg.recipient)

    def _add_alarms(self, function, email: str) -> None:
        topic = sns.Topic(self, "Alerts")
        topic.add_subscription(subscriptions.EmailSubscription(email))

        failed = cloudwatch.Alarm(
            self, "RunFailed",
            alarm_description="The daily job digest failed. Check the Lambda logs.",
            metric=function.metric_errors(period=Duration.minutes(5), statistic="Sum"),
            threshold=1,
            evaluation_periods=1,
            comparison_operator=(
                cloudwatch.ComparisonOperator.GREATER_THAN_OR_EQUAL_TO_THRESHOLD),
            treat_missing_data=cloudwatch.TreatMissingData.NOT_BREACHING,
        )
        # 26 hours rather than 24 leaves room for the clock change in autumn.
        # Lambda reports nothing when it does not run, so FILL turns gaps into 0.
        missing = cloudwatch.Alarm(
            self, "DidNotRun",
            alarm_description="The daily job digest has not run for 26 hours.",
            metric=cloudwatch.MathExpression(
                expression="FILL(runs, 0)",
                using_metrics={"runs": function.metric_invocations(
                    period=Duration.hours(1), statistic="Sum")},
                period=Duration.hours(1),
            ),
            threshold=1,
            evaluation_periods=26,
            comparison_operator=cloudwatch.ComparisonOperator.LESS_THAN_THRESHOLD,
            treat_missing_data=cloudwatch.TreatMissingData.BREACHING,
        )
        for alarm in (failed, missing):
            alarm.add_alarm_action(actions.SnsAction(topic))

    def _add_budget(self, email: str) -> None:
        """Warns at $10 a month for the whole account. It does not stop spending."""
        budgets.CfnBudget(
            self, "MonthlyBudget",
            budget=budgets.CfnBudget.BudgetDataProperty(
                budget_type="COST",
                time_unit="MONTHLY",
                budget_limit=budgets.CfnBudget.SpendProperty(amount=10, unit="USD"),
                # Count usage before credits; otherwise credits hide the spending.
                cost_types=budgets.CfnBudget.CostTypesProperty(include_credit=False),
            ),
            notifications_with_subscribers=[
                budgets.CfnBudget.NotificationWithSubscribersProperty(
                    notification=budgets.CfnBudget.NotificationProperty(
                        notification_type="ACTUAL",
                        comparison_operator="GREATER_THAN",
                        threshold=100,
                        threshold_type="PERCENTAGE",
                    ),
                    subscribers=[budgets.CfnBudget.SubscriberProperty(
                        subscription_type="EMAIL", address=email)],
                )],
        )

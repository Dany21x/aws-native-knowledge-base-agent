"""Throwaway: can the personal account deploy via CDK, and does it bootstrap exist?"""

import boto3
from botocore.exceptions import ClientError

OUT = r"C:\Users\danie\AppData\Local\Temp\personal_check.txt"
L = []
s = boto3.Session(profile_name="bedrock-dev-user")
region = s.region_name or "us-east-1"


def code(e):
    return e.response["Error"]["Code"]


try:
    acct = s.client("sts").get_caller_identity()["Account"]
    L.append(f"account: {acct}   region: {region}")
except ClientError as e:
    L.append("identity FAILED: " + code(e))
    open(OUT, "w", encoding="utf-8").write("\n".join(L))
    raise SystemExit

try:
    v = s.client("ssm", region_name=region).get_parameter(Name="/cdk-bootstrap/hnb659fds/version")
    L.append(f"bootstrap version: {v['Parameter']['Value']}")
except ClientError as e:
    L.append(f"bootstrap: {code(e)} (likely NOT cdk-bootstrapped)")

for suffix in ["deploy-role", "file-publishing-role", "lookup-role"]:
    arn = f"arn:aws:iam::{acct}:role/cdk-hnb659fds-{suffix}-{acct}-{region}"
    try:
        s.client("sts").assume_role(RoleArn=arn, RoleSessionName="check")
        L.append(f"assume {suffix:<20} OK")
    except ClientError as e:
        L.append(f"assume {suffix:<20} {code(e)}")

try:
    s.client("cloudformation", region_name=region).list_stacks(
        StackStatusFilter=["CREATE_COMPLETE"]
    )
    L.append("cloudformation:ListStacks OK")
except ClientError as e:
    L.append("cloudformation:ListStacks " + code(e))

open(OUT, "w", encoding="utf-8").write("\n".join(L))
print("wrote", OUT)

import json
import os
from datetime import datetime, timezone
from decimal import Decimal
from typing import Dict

import boto3
import requests

import chain
import config


def handler(event, context):
    print(f"event is {event}")

    http_method = event.get("httpMethod", "POST")
    path = event.get("path", "/")

    if http_method == "GET" and path == "/usage":
        return handle_get_usage()

    body = json.loads(event["body"])

    validate_response = validate_inputs(body)
    if validate_response:
        return validate_response

    prompt = body['prompt']
    session_id = body["session_id"]

    print(f"prompt is {prompt}")
    print(f"session_id is {session_id}")

    response, session_id, token_usage = chain.run(
        api_key=get_api_key(),
        session_id=session_id,
        prompt=prompt
    )

    save_token_usage(token_usage)

    return build_response({
        "response": response,
        "session_id": session_id
    })


def handle_get_usage():
    """Retrieve aggregated token usage metrics from DynamoDB."""
    dynamodb = boto3.resource('dynamodb')
    table = dynamodb.Table(config.config.TOKEN_USAGE_TABLE_NAME)

    try:
        result = table.get_item(Key={'stats_key': config.config.TOKEN_USAGE_STATS_KEY})
        item = result.get('Item')

        if not item:
            return build_response({
                "request_count": 0,
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": 0,
                "last_updated_at": None
            })

        return build_response({
            "request_count": int(item.get('request_count', 0)),
            "prompt_tokens": int(item.get('prompt_tokens', 0)),
            "completion_tokens": int(item.get('completion_tokens', 0)),
            "total_tokens": int(item.get('total_tokens', 0)),
            "last_updated_at": item.get('last_updated_at')
        })
    except Exception as e:
        print(f"Error fetching usage: {e}")
        return {
            "statusCode": 500,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps({"error": "Failed to fetch usage statistics"})
        }


def save_token_usage(token_usage: Dict):
    """Atomically increment token usage counters in DynamoDB."""
    try:
        dynamodb = boto3.resource('dynamodb')
        table = dynamodb.Table(config.config.TOKEN_USAGE_TABLE_NAME)
        table.update_item(
            Key={'stats_key': config.config.TOKEN_USAGE_STATS_KEY},
            UpdateExpression=(
                'ADD request_count :req, prompt_tokens :pt, '
                'completion_tokens :ct, total_tokens :tt '
                'SET last_updated_at = :ts'
            ),
            ExpressionAttributeValues={
                ':req': Decimal('1'),
                ':pt': Decimal(str(token_usage.get('prompt_tokens', 0))),
                ':ct': Decimal(str(token_usage.get('completion_tokens', 0))),
                ':tt': Decimal(str(token_usage.get('total_tokens', 0))),
                ':ts': datetime.now(timezone.utc).isoformat()
            }
        )
    except Exception as e:
        print(f"Error saving token usage: {e}")


def validate_inputs(body: Dict):
    for input_name in ['prompt', 'session_id']:
        if input_name not in body:
            return build_response({
                "status": "error",
                "message": f"{input_name} missing in payload"
            })
    return ""


def build_response(body: Dict):
    return {
        "statusCode": 200,
        "headers": {
            "Content-Type": "application/json"
        },
        "body": json.dumps(body)
    }


def get_api_key():
    """Fetches the api keys saved in Secrets Manager"""

    headers = {"X-Aws-Parameters-Secrets-Token": os.environ.get('AWS_SESSION_TOKEN')}
    secrets_extension_endpoint = "http://localhost:2773" + \
        "/secretsmanager/get?secretId=" + \
        config.config.API_KEYS_SECRET_NAME

    r = requests.get(secrets_extension_endpoint, headers=headers)
    secret = json.loads(json.loads(r.text)["SecretString"])

    return secret["openai-api-key"]

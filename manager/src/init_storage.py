"""One-shot Compose setup for the bucket and browser upload CORS."""

import asyncio
import os

import aioboto3
from botocore.config import Config
from botocore.exceptions import ClientError

from src.config import S3DocumentStorageConfig


async def main():
    config = S3DocumentStorageConfig()
    origins = [
        origin.strip()
        for origin in os.environ["FRONTEND_ORIGINS"].split(",")
        if origin.strip()
    ]
    if not origins:
        raise ValueError("FRONTEND_ORIGINS must contain at least one origin")
    async with aioboto3.Session().client(
        "s3",
        endpoint_url=config.url,
        region_name=config.region,
        aws_access_key_id=config.access_key,
        aws_secret_access_key=config.secret_key.get_secret_value(),
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    ) as client:
        try:
            await client.head_bucket(Bucket=config.bucket)
        except ClientError as error:
            if error.response["ResponseMetadata"]["HTTPStatusCode"] != 404:
                raise
            params = {"Bucket": config.bucket}
            if config.region != "us-east-1":
                params["CreateBucketConfiguration"] = {
                    "LocationConstraint": config.region
                }
            await client.create_bucket(**params)
        await client.put_bucket_cors(
            Bucket=config.bucket,
            CORSConfiguration={
                "CORSRules": [
                    {
                        "ID": "classroom-frontend",
                        "AllowedOrigins": origins,
                        "AllowedMethods": ["PUT"],
                        "AllowedHeaders": ["Content-Type", "x-amz-checksum-sha256"],
                        "MaxAgeSeconds": 300,
                    }
                ]
            },
        )
        print("S3 bucket and frontend CORS ready")


if __name__ == "__main__":
    asyncio.run(main())

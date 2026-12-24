"""Run Airflow workers with the task SDK connected to this session's API."""
import os

import httpx2
from airflow.__main__ import main
from airflow.sdk.api.client import Client
from airflow.sdk.execution_time import supervisor


class SessionClient(Client):
    def __init__(self, **kwargs):
        path = os.path.join(os.environ["AI_READY_RUNTIME"], "airflow.sock")
        super().__init__(transport=httpx2.HTTPTransport(uds=path), **kwargs)


if __name__ == "__main__":
    supervisor.Client = SessionClient
    main()

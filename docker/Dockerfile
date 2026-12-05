FROM mcr.microsoft.com/playwright/python:v1.49.0-noble

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    POETRY_VIRTUALENVS_IN_PROJECT=true \
    POETRY_NO_INTERACTION=1

WORKDIR /app

RUN pip install --no-cache-dir "poetry>=1.8,<2.2"

COPY pyproject.toml poetry.lock* ./
RUN poetry install --only main --no-root

COPY src ./src
COPY apps ./apps
COPY tests ./tests

RUN poetry install --only-root

ENV HEALTRIAGE_LLM_PROVIDER=mock \
    HEALTRIAGE_APP_PROFILE=apps/saucedemo.yaml

CMD ["poetry", "run", "pytest", "tests/e2e", "--alluredir=allure-results"]

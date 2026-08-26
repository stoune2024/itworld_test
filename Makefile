.PHONY: up test lint migrate shell

up:
	docker compose up --build

test:
	docker compose run --rm web pytest

lint:
	ruff check .

migrate:
	docker compose run --rm web python manage.py migrate

shell:
	docker compose run --rm web python manage.py shell

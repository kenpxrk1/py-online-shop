COMPOSE = docker compose --env-file ../.env -f docker-compose.yaml

.PHONY: help config pull up down restart ps status logs logs-db logs-pgadmin psql db-shell destroy

help:
	@echo "Py Online Shop infrastructure"
	@echo ""
	@echo "Available commands:"
	@echo "  make config       Validate Docker Compose configuration"
	@echo "  make pull         Download Docker images"
	@echo "  make up           Start all infrastructure services"
	@echo "  make down         Stop services (preserve volumes)"
	@echo "  make restart      Restart all services"
	@echo "  make ps           Show service status"
	@echo "  make status       Show service status and health"
	@echo "  make logs         Follow logs of all services"
	@echo "  make logs-db      Follow PostgreSQL logs"
	@echo "  make logs-pgadmin Follow pgAdmin logs"
	@echo "  make psql         Open PostgreSQL console"
	@echo "  make db-shell     Open shell inside PostgreSQL container"
	@echo "  make destroy      Stop services and DELETE volumes"

config:
	$(COMPOSE) config

pull:
	$(COMPOSE) pull

up:
	$(COMPOSE) up -d

down:
	$(COMPOSE) down

restart:
	$(COMPOSE) restart

ps:
	$(COMPOSE) ps

status:
	$(COMPOSE) ps

logs:
	$(COMPOSE) logs -f

logs-db:
	$(COMPOSE) logs -f postgres

logs-pgadmin:
	$(COMPOSE) logs -f pgadmin

psql:
	$(COMPOSE) exec postgres psql -U postgres -d online_shop_db

db-shell:
	$(COMPOSE) exec postgres sh

destroy:
	@echo "WARNING: This will permanently delete PostgreSQL and pgAdmin volumes!"
	@printf "Are you sure? Type 'yes' to continue: "; \
	read answer; \
	if [ "$$answer" = "yes" ]; then \
		$(COMPOSE) down -v; \
	else \
		echo "Cancelled."; \
	fi

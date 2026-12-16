
# Infrastructure

Infrastructure configuration Py Online Shop project. (Only for local application development)

The current infrastructure consists of:

- **PostgreSQL 17** — relational database.
- **pgAdmin 4** — web interface for PostgreSQL administration.
- **Docker Compose** — container orchestration.
- **Docker Volumes** — persistent storage for database and pgAdmin data.

## Project structure

```text
infra/
├── docker-compose.yaml
├── Makefile
└── README.md
```

## Prerequisites

Before starting the infrastructure, make sure you have installed:

- Docker Engine or Docker Desktop.
- Docker Compose v2.
- GNU Make.

## Configuration

The infrastructure uses environment variables from the root `.env` file.

Example:

```env
POSTGRES_PORT=5432
PGADMIN_PORT=5050
```

The application database connection string is configured separately:

```env
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/online_shop_db
```

Do not commit `.env` to the repository.

## Start infrastructure

Run commands from the `infra` directory:

```bash
cd infra
```

Validate the Docker Compose configuration:

```bash
make config
```

Download required images:

```bash
make pull
```

Start all services:

```bash
make up
```

Check service status:

```bash
make ps
```

PostgreSQL should become healthy after initialization.

## Available commands

| Command | Description |
|---|---|
| `make help` | Show available commands |
| `make config` | Validate Compose configuration |
| `make pull` | Download Docker images |
| `make up` | Start all services |
| `make down` | Stop services without deleting data |
| `make restart` | Restart all services |
| `make ps` | Show container status |
| `make status` | Show container status |
| `make logs` | Follow logs of all services |
| `make logs-db` | Follow PostgreSQL logs |
| `make logs-pgadmin` | Follow pgAdmin logs |
| `make psql` | Open PostgreSQL console |
| `make db-shell` | Open shell inside PostgreSQL container |
| `make destroy` | Stop services and delete volumes |

## PostgreSQL

Connection parameters:

| Parameter | Value |
|---|---|
| Host (local application) | `localhost` |
| Port | `5432` |
| Database | `online_shop_db` |
| Username | `postgres` |
| Password | `postgres` |

Open PostgreSQL console:

```bash
make psql
```

Example SQL query:

```sql
SELECT version();

SELECT current_database(), current_user;
```

Exit PostgreSQL console:

```sql
\q
```

## pgAdmin

pgAdmin is available at:

http://localhost:5050

Default credentials:

| Parameter | Value |
|---|---|
| Email | `admin@example.com` |
| Password | `admin` |

To register the PostgreSQL server in pgAdmin:

1. Open **Register → Server**.
2. In the **General** tab, enter `Online Shop PostgreSQL`.
3. In the **Connection** tab, specify:

| Parameter | Value |
|---|---|
| Host name/address | `postgres` |
| Port | `5432` |
| Maintenance database | `online_shop_db` |
| Username | `postgres` |
| Password | `postgres` |

Use `postgres` as the host because pgAdmin and PostgreSQL communicate through the Docker Compose network.

## Data persistence

The infrastructure uses named Docker volumes:

- `postgres_data` — PostgreSQL data.
- `pgadmin_data` — pgAdmin configuration and data.

Stopping containers with `make down` does not delete these volumes.

**Warning:** `make destroy` permanently deletes both volumes and all stored data.

Use it only when you intentionally want to reset the infrastructure.

## Troubleshooting

### PostgreSQL is not healthy

Check PostgreSQL logs:

```bash
make logs-db
```

Check container status:

```bash
make ps
```

### Port is already allocated

If port `5432` or `5050` is already occupied, change the corresponding value in the root `.env`:

```env
POSTGRES_PORT=5433
PGADMIN_PORT=5051
```

Remember to update the application's `DATABASE_URL` if the PostgreSQL host port changes.

### Restart infrastructure

```bash
make restart
```

If the configuration itself has changed, recreate the containers:

```bash
make down
make up
```

# Docker Setup for OLLAMA RAG Project

This directory includes Docker configuration files to run the Django RAG application with Ollama.

## Files

- **Dockerfile**: Builds the Django application image
- **docker-compose.yml**: Orchestrates both the Django app and Ollama services
- **.dockerignore**: Specifies files to exclude from the Docker build context

## Quick Start

### Prerequisites

- Docker and Docker Compose installed
- ~20GB disk space (for Ollama models)

### Running with Docker Compose

1. **Build and start all services:**

```bash
docker-compose up --build
```

This will:
- Pull the Ollama image
- Build the Django application
- Start both services and create a shared network

2. **Pull required models (first time only):**

Once Ollama is running, open a new terminal and pull the models:

```bash
docker exec ollama_service ollama pull embeddinggemma
docker exec ollama_service ollama pull llama3.2:3b
```

3. **Access the application:**

- Web UI: http://localhost:8000
- Ollama API: http://localhost:11434

### Building the Docker Image

```bash
docker build -t ollama-rag-app .
```

### Running Django Container Only

```bash
# Build the image
docker build -t ollama-rag-app .

# Option A: connect to Ollama running on your host machine
docker run -p 8000:8000 -e OLLAMA_HOST=http://host.docker.internal:11434 -v $(pwd):/app ollama-rag-app

# Option B: connect to Ollama container on the same Docker network
# (first create network and start ollama container there)
# docker network create rag_network
# docker run -d --name ollama_service --network rag_network -p 11434:11434 ollama/ollama:latest
# docker run -p 8000:8000 --network rag_network -e OLLAMA_HOST=http://ollama_service:11434 -v $(pwd):/app ollama-rag-app
```

The container startup now runs `python manage.py migrate` automatically before
starting Django, so a fresh image works without a prebuilt `db.sqlite3`.

Note: You'll need Ollama reachable at the configured `OLLAMA_HOST`.

## Environment Variables

You can customize behavior with environment variables in `docker-compose.yml`:

- `DEBUG`: Set to `False` for production
- `ALLOWED_HOSTS`: Comma-separated list of allowed hosts
- `OLLAMA_HOST`: URL where Ollama is accessible (recommended)
- `OLLAMA_BASE_URL`: Backward-compatible alias for Ollama URL

## Stopping Services

```bash
docker-compose down
```

To also remove volumes:

```bash
docker-compose down -v
```

## Troubleshooting

### Django can't connect to Ollama

Ensure both services are running and on the same network:

```bash
docker-compose ps
```

### Permission denied errors

On Linux, you may need to run with `sudo`:

```bash
sudo docker-compose up
```

### Port already in use

Change ports in `docker-compose.yml`:
- Django: Change `8000:8000` to `8001:8000` (for example)
- Ollama: Change `11434:11434` to `11435:11434`

## Production Notes

For production deployment:

1. Update `DEBUG=False` in django-compose.yml
2. Use a production WSGI server (gunicorn, uWSGI) instead of Django's development server
3. Set `ALLOWED_HOSTS` to your actual domain names
4. Use environment-specific `.env` files
5. Consider using a reverse proxy (nginx) in front of Django

## Additional Resources

- [Django Docker Documentation](https://docs.djangoproject.com/en/stable/howto/deployment/wsgi/gunicorn/)
- [Ollama Docker Setup](https://ollama.ai/docs/docker)
- [Docker Compose Documentation](https://docs.docker.com/compose/)

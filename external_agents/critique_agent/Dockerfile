# Critique agent (A2A server). Python version = requires-python of the main project's pyproject.toml.
# No keys or credentials in the image: GOOGLE_API_KEY etc. come from the runtime environment
# (docker run --env-file .env, or Hugging Face secrets/variables).
FROM python:3.15.2-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HOST=0.0.0.0 \
    PORT=7860

# Non-root user with UID 1000 (required by Hugging Face Docker Spaces)
RUN useradd --create-home --uid 1000 user
WORKDIR /home/user/app

COPY --chown=user requirements.txt .
RUN pip install -r requirements.txt

COPY --chown=user schema.py prompt.py agent.py auth.py server.py ./

USER user
EXPOSE 7860

# Exec form (uvicorn gets SIGTERM directly); server.py reads HOST and PORT from the environment
CMD ["python", "server.py"]

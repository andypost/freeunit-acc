# Residents of the town in containers, see ../agents.py.  Context: this repository.
FROM python:3.13-slim AS simple
ENV PYTHONUNBUFFERED=1 HOME=/tmp
COPY play/bot.py town/agent/inside.py town/agent/ask.py /agent/
ENTRYPOINT ["python3", "/agent/inside.py"]

# The SDK brings the program of Claude Code with it.
FROM python:3.13-slim AS claude
ENV PYTHONUNBUFFERED=1 HOME=/tmp
RUN pip install --no-cache-dir --no-compile claude-agent-sdk==0.2.205
COPY --from=simple /agent /agent
ENTRYPOINT ["python3", "/agent/inside.py"]

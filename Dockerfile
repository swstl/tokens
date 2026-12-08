FROM docker.io/library/python:3.13-alpine
RUN apk add --no-cache rsvg-convert font-inter
WORKDIR /app
COPY server.py index.html ./
COPY lang ./lang
RUN mkdir /data
ENV DB=/data/tokens.db PORT=8000
EXPOSE 8000
STOPSIGNAL SIGINT
CMD ["python", "-u", "server.py"]

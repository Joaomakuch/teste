`docker build -t tcc-collector:v5 .`

`docker tag tcc-collector:v5 ghcr.io/marcos-travasso/tcc-collector:v5`

`docker push ghcr.io/marcos-travasso/tcc-collector:v5`

No VPS:

`docker pull ghcr.io/marcos-travasso/tcc-collector:v5`

Deploy via Dockerfile

```dockerfile
FROM ghcr.io/marcos-travasso/tcc-collector:v5
```
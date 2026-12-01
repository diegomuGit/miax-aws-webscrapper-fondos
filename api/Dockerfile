# Imagen Lambda de la API (FastAPI). No es una etapa del pipeline y no usa common/.
# Construir desde la raíz del repo: docker build -f api/Dockerfile .
FROM public.ecr.aws/lambda/python:3.14

COPY api/requirements.txt ${LAMBDA_TASK_ROOT}
RUN pip install --no-cache-dir -r ${LAMBDA_TASK_ROOT}/requirements.txt --target "${LAMBDA_TASK_ROOT}"

COPY api/consultas.py api/app.py ${LAMBDA_TASK_ROOT}/

CMD ["app.handler"]

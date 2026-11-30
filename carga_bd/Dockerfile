# Imagen Lambda de la etapa 4: carga en Aurora PostgreSQL de los datos de los KID.
# Construir desde la raíz del repo: docker build -f carga_bd/Dockerfile .
FROM public.ecr.aws/lambda/python:3.14

COPY carga_bd/requirements.txt ${LAMBDA_TASK_ROOT}
RUN pip install --no-cache-dir -r ${LAMBDA_TASK_ROOT}/requirements.txt --target "${LAMBDA_TASK_ROOT}"

COPY common/ ${LAMBDA_TASK_ROOT}/common/
COPY carga_bd/cargar_kids.py carga_bd/app.py ${LAMBDA_TASK_ROOT}/

CMD ["app.handler"]

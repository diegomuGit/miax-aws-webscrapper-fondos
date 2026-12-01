"""Crea en Aurora PostgreSQL el usuario de solo lectura de la API y guarda su contraseña.

Se ejecuta a mano, en local y con credenciales de administrador, después de crear con Terraform el
secreto vacío pipeline-fondos-bd-lectura y de cargar algún KID (la vista kids_actuales debe existir).

La contraseña se genera en memoria y no se muestra: solo se guarda en Secrets Manager. A PostgreSQL
se le envía el verificador SCRAM, igual que hace \\password de psql, así que tampoco puede aparecer
en los registros de la base de datos. Si se vuelve a ejecutar, se renueva la contraseña.

Necesita las variables de entorno BD_CLUSTER_ARN, BD_SECRET_ARN (el secreto del administrador) y
BD_NOMBRE.

Uso:
    python scripts/crear_usuario_lectura.py
"""

import base64
import hashlib
import hmac
import json
import secrets
import sys
from pathlib import Path

import boto3
from botocore.exceptions import BotoCoreError, ClientError

# Raíz del repo y carpeta de la etapa 4 en el path, para reutilizar BaseDatos
RAIZ = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(RAIZ), str(RAIZ / "carga_bd")]
from cargar_kids import BaseDatos  # noqa: E402
from common import almacenamiento_s3 as alm  # noqa: E402

USUARIO = "api_lectura"
SECRETO = "pipeline-fondos-bd-lectura"  # el mismo nombre que en terraform/api.tf
ITERACIONES = 4096  # las que usa PostgreSQL por defecto


def verificador_scram(clave: str, sal: bytes) -> str:
    """Lo que guarda PostgreSQL para comprobar una contraseña (SCRAM-SHA-256, RFC 5802 y 7677).

    Sirve para comprobar la contraseña, pero no permite recuperarla directamente.
    """
    def base64_texto(datos: bytes) -> str:
        return base64.b64encode(datos).decode("ascii")

    clave_con_sal = hashlib.pbkdf2_hmac("sha256", clave.encode("ascii"), sal, ITERACIONES)
    clave_cliente = hmac.digest(clave_con_sal, b"Client Key", "sha256")
    clave_guardada = hashlib.sha256(clave_cliente).digest()
    clave_servidor = hmac.digest(clave_con_sal, b"Server Key", "sha256")
    return (
        f"SCRAM-SHA-256${ITERACIONES}:{base64_texto(sal)}"
        f"${base64_texto(clave_guardada)}:{base64_texto(clave_servidor)}"
    )


def literal_sql(texto: str) -> str:
    """Literal de PostgreSQL con «:» y «$» como escapes, porque la Data API usa «:nombre» para los parámetros.

    Solo se usa con el verificador, que no contiene comillas ni barras invertidas.
    """
    return "E'" + texto.replace(":", r"\x3a").replace("$", r"\x24") + "'"


def crear_usuario(bd: BaseDatos) -> None:
    """Crea el usuario si no existe y le da permiso para leer solo la vista kids_actuales."""
    existe = bd.ejecutar("SELECT rolname FROM pg_roles WHERE rolname = :usuario", {"usuario": USUARIO})["records"]
    if existe:
        print(f"El usuario {USUARIO} ya existe: se renueva su contraseña")
    else:
        bd.ejecutar(f"CREATE ROLE {USUARIO} LOGIN")
        print(f"Usuario {USUARIO} creado")

    base = bd.conexion["database"]
    for sentencia in (
        f'GRANT CONNECT ON DATABASE "{base}" TO {USUARIO}',
        f"GRANT USAGE ON SCHEMA public TO {USUARIO}",
        f"GRANT SELECT ON kids_actuales TO {USUARIO}",
        # Por defecto, PostgreSQL permite crear tablas temporales a todos los usuarios
        f'REVOKE TEMPORARY ON DATABASE "{base}" FROM PUBLIC',
    ):
        bd.ejecutar(sentencia)
    print("Permisos asignados: solo lectura de la vista kids_actuales")


def main() -> int:
    contrasena_cambiada = False
    try:
        bd = BaseDatos()
        arn = bd.conexion["resourceArn"]
        region = arn.split(":")[3]

        # Antes de cambiar nada, se comprueba que existen el secreto y el clúster
        gestor_secretos = boto3.client("secretsmanager", region_name=region)
        gestor_secretos.describe_secret(SecretId=SECRETO)
        cluster = boto3.client("rds", region_name=region).describe_db_clusters(DBClusterIdentifier=arn)["DBClusters"][0]

        crear_usuario(bd)

        clave = secrets.token_urlsafe(32)
        verificador = verificador_scram(clave, secrets.token_bytes(16))
        bd.ejecutar(f"ALTER ROLE {USUARIO} PASSWORD {literal_sql(verificador)}")
        contrasena_cambiada = True

        # Estructura que documenta Secrets Manager para PostgreSQL
        gestor_secretos.put_secret_value(
            SecretId=SECRETO,
            SecretString=json.dumps({
                "engine": "postgres",
                "host": cluster["Endpoint"],
                "port": cluster["Port"],
                "dbname": bd.conexion["database"],
                "username": USUARIO,
                "password": clave,
                "dbClusterIdentifier": cluster["DBClusterIdentifier"],
            }),
        )
    except (alm.ErrorEtapa, BotoCoreError, ClientError) as e:
        print(f"[error] {e}")
        if contrasena_cambiada:
            print("La contraseña ha cambiado, pero puede que no se haya guardado: vuelve a ejecutar el script")
        return 1

    print(f"Contraseña guardada en el secreto {SECRETO} (no se muestra)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

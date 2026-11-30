# Base de datos de los KID: Aurora PostgreSQL Serverless v2, a la que se accede con la Data API.

data "aws_vpc" "predeterminada" {
  default = true
}

data "aws_subnets" "predeterminadas" {
  filter {
    name   = "vpc-id"
    values = [data.aws_vpc.predeterminada.id]
  }
}

resource "aws_db_subnet_group" "bd" {
  name       = "pipeline-fondos-bd"
  subnet_ids = data.aws_subnets.predeterminadas.ids
}

# Sin reglas: nadie se conecta por red a la base de datos, solo se usa la Data API (HTTPS e IAM).
# La descripción va sin tildes porque AWS no las admite en los grupos de seguridad.
resource "aws_security_group" "bd" {
  name        = "pipeline-fondos-bd"
  description = "Base de datos de pipeline-fondos (sin acceso por red)"
  vpc_id      = data.aws_vpc.predeterminada.id
}

resource "aws_rds_cluster" "bd" {
  cluster_identifier = "pipeline-fondos-bd"
  engine             = "aurora-postgresql"
  engine_mode        = "provisioned" # es el modo que usa Serverless v2
  engine_version     = var.version_postgres
  database_name      = "fondos"

  # RDS crea la contraseña, la guarda en Secrets Manager y la rota
  master_username             = "administrador"
  manage_master_user_password = true

  enable_http_endpoint   = true # Data API
  db_subnet_group_name   = aws_db_subnet_group.bd.name
  vpc_security_group_ids = [aws_security_group.bd.id]
  storage_encrypted      = true
  deletion_protection    = true
  skip_final_snapshot    = true # los datos se pueden volver a cargar desde S3

  serverlessv2_scaling_configuration {
    min_capacity             = 0 # se pausa cuando no se usa
    max_capacity             = 1
    seconds_until_auto_pause = 300
  }
}

resource "aws_rds_cluster_instance" "bd" {
  identifier           = "pipeline-fondos-bd-1"
  cluster_identifier   = aws_rds_cluster.bd.id
  engine               = aws_rds_cluster.bd.engine
  engine_version       = aws_rds_cluster.bd.engine_version
  instance_class       = "db.serverless"
  db_subnet_group_name = aws_db_subnet_group.bd.name
  publicly_accessible  = false

  # La versión solo se cambia en var.version_postgres, para que no difiera de la de Terraform
  auto_minor_version_upgrade = false
}

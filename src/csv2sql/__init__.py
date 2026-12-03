"""csv2sql: convierte CSV y Excel en SQL infiriendo tipos y relaciones."""

__version__ = "0.1.0"

from .core import cargar, describir, generar_sql, inferir_relaciones

__all__ = ["__version__", "cargar", "describir", "generar_sql", "inferir_relaciones"]

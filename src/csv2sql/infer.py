"""Inferencia de tipos, nulos, unicidad y llave primaria a partir de los valores de cada columna."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

NULOS = {"", "null", "none", "nan", "n/a", "na", "-", "\\n"}
VERDADEROS = {"true", "t", "si", "sí", "s", "yes", "y", "verdadero"}
FALSOS = {"false", "f", "no", "n", "falso"}

_INT = re.compile(r"^[+-]?\d+$")
_DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d")
_DATETIME_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M", "%d/%m/%Y %H:%M:%S",
                     "%d/%m/%Y %H:%M", "%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%d %H:%M:%S.%f")

# Orden de generalidad: si una columna no cabe en un tipo, se prueba el siguiente.
TIPOS = ("boolean", "integer", "bigint", "decimal", "date", "datetime", "text")


def es_nulo(valor: str | None) -> bool:
    return valor is None or valor.strip().lower() in NULOS


def identificador(nombre: str) -> str:
    """Convierte un encabezado en un identificador SQL snake_case sin tildes."""
    sin = unicodedata.normalize("NFKD", nombre).encode("ascii", "ignore").decode()
    sin = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", sin.strip())
    sin = re.sub(r"[^A-Za-z0-9]+", "_", sin).strip("_").lower()
    if not sin:
        sin = "columna"
    if sin[0].isdigit():
        sin = "c_" + sin
    return sin


def nombres_unicos(encabezados: list[str]) -> list[str]:
    vistos: dict[str, int] = {}
    out = []
    for h in encabezados:
        base = identificador(h)
        if base in vistos:
            vistos[base] += 1
            base = f"{base}_{vistos[base]}"
        else:
            vistos[base] = 1
        out.append(base)
    return out


def a_decimal(valor: str, separador_decimal: str = ".") -> Decimal | None:
    v = valor.strip().replace(" ", "").replace("$", "")
    if separador_decimal == ",":
        v = v.replace(".", "").replace(",", ".")
    elif v.count(",") and v.count("."):
        v = v.replace(",", "")  # 1,234.56
    if not re.fullmatch(r"[+-]?(\d+\.?\d*|\.\d+)", v):
        return None
    try:
        return Decimal(v)
    except InvalidOperation:  # pragma: no cover - el regex ya filtra
        return None


def a_fecha(valor: str) -> date | None:
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(valor.strip(), fmt).date()
        except ValueError:
            continue
    return None


def a_fecha_hora(valor: str) -> datetime | None:
    for fmt in _DATETIME_FORMATS:
        try:
            return datetime.strptime(valor.strip(), fmt)
        except ValueError:
            continue
    return None


def _cabe(tipo: str, valor: str, separador_decimal: str) -> bool:
    v = valor.strip()
    if tipo == "boolean":
        return v.lower() in VERDADEROS | FALSOS
    if tipo in ("integer", "bigint"):
        if not _INT.match(v):
            return False
        digitos = v.lstrip("+-")
        if len(digitos) > 1 and digitos.startswith("0"):
            return False  # "05001" es un código, no un número: se conserva como texto
        limite = 2**31 if tipo == "integer" else 2**63
        return -limite <= int(v) < limite
    if tipo == "decimal":
        d = a_decimal(v, separador_decimal)
        if d is None:
            return False
        entera = v.lstrip("+-").split("," if separador_decimal == "," else ".")[0]
        return not (len(entera) > 1 and entera.startswith("0") and entera.isdigit())
    if tipo == "date":
        return a_fecha(v) is not None
    if tipo == "datetime":
        return a_fecha_hora(v) is not None or a_fecha(v) is not None
    return True


@dataclass
class Columna:
    nombre: str
    original: str
    tipo: str = "text"
    nullable: bool = False
    unica: bool = False
    longitud: int = 0
    precision: int = 0
    escala: int = 0
    referencia: tuple[str, str] | None = None
    muestras: list[str] = field(default_factory=list, repr=False)


def inferir_columna(nombre: str, original: str, valores: list[str], separador_decimal: str = ".") -> Columna:
    col = Columna(nombre, original)
    presentes = [v.strip() for v in valores if not es_nulo(v)]
    col.nullable = len(presentes) < len(valores)
    col.longitud = max((len(v) for v in presentes), default=0)
    col.unica = bool(presentes) and len(set(presentes)) == len(presentes) and not col.nullable
    col.muestras = presentes[:3]
    if not presentes:
        col.tipo = "text"
        col.nullable = True
        return col
    candidatos = list(TIPOS)
    # 0/1 se tratan como enteros, no como booleanos, salvo que haya palabras como si/no.
    if all(v in ("0", "1") for v in presentes):
        candidatos.remove("boolean")
    for tipo in candidatos:
        if all(_cabe(tipo, v, separador_decimal) for v in presentes):
            col.tipo = tipo
            break
    if col.tipo == "boolean":
        col.unica = False  # con dos valores posibles, "única" solo es una casualidad de la muestra
    if col.tipo == "decimal":
        partes = [str(a_decimal(v, separador_decimal)).lstrip("-").split(".") for v in presentes]
        col.escala = max((len(p[1]) if len(p) > 1 else 0) for p in partes)
        enteros = max(len(p[0]) for p in partes)
        col.precision = min(38, max(enteros + col.escala, 1))
        if col.escala == 0 and col.precision <= 18:
            col.tipo = "bigint" if col.precision > 9 else "integer"
    return col


def elegir_pk(tabla: str, columnas: list[Columna], forzada: str | None = None) -> str | None:
    """Elige la llave primaria: la indicada, ``id``, ``<tabla>_id``, ``id_<tabla>`` o ``codigo``, si es única."""
    if forzada:
        nombre = identificador(forzada)
        if not any(c.nombre == nombre for c in columnas):
            raise ValueError(f"La tabla {tabla} no tiene la columna {forzada!r} para usar como llave primaria")
        return nombre
    singular = tabla.removesuffix("s")
    preferidas = ["id", f"{tabla}_id", f"{singular}_id", f"id_{tabla}", f"id_{singular}", "codigo", f"codigo_{singular}"]
    por_nombre = {c.nombre: c for c in columnas}
    for nombre in preferidas:
        c = por_nombre.get(nombre)
        if c and c.unica and c.tipo != "boolean":
            return nombre
    return None

import os
import io
import re
import csv
import uuid
import pandas as pd
from datetime import datetime
from typing import List, Tuple, Dict, Any, Optional
from sqlalchemy.orm import Session
from sqlalchemy import text, inspect
from app.models.business_data import Customer, Product, Order, OrderItem
from app.models.dataset import DatasetRegistry

ALLOWED_EXTENSIONS = {".csv", ".xlsx", ".xls"}
ALLOWED_MIME_TYPES = {
    ".csv": {"text/csv", "application/csv", "text/plain", "application/vnd.ms-excel", "application/octet-stream"},
    ".xlsx": {
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/octet-stream",
        "application/zip",
    },
    ".xls": {"application/vnd.ms-excel", "application/octet-stream"},
}
CSV_ENCODINGS = ("utf-8-sig", "utf-8", "latin-1")
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
SAFE_UPLOADED_TABLE_RE = re.compile(r"^uploaded_[a-z0-9_]{1,54}$")
MAX_FILE_SIZE_BYTES = 25 * 1024 * 1024  # 25 MB limit


def sanitize_identifier(identifier: str, default_prefix: str = "col") -> str:
    """
    Sanitizes a string to be a safe SQL table/column identifier.
    Removes unsafe characters, enforces alphanumeric + underscores, and prevents SQL injection.
    """
    if not identifier:
        return f"{default_prefix}_1"
    cleaned = re.sub(r'[^a-zA-Z0-9_]', '_', str(identifier).strip())
    cleaned = re.sub(r'_+', '_', cleaned).strip('_')
    if not cleaned or not re.match(r'^[a-zA-Z_]', cleaned):
        cleaned = f"{default_prefix}_{cleaned}"
    return cleaned.lower()[:63]


def validate_csv_data(data_dir: str) -> Tuple[bool, List[str]]:
    """
    Validates CSV data files for schema correctness, integrity, non-nulls, and foreign key references.
    Returns (is_valid, list_of_error_strings).
    """
    errors: List[str] = []

    customers_path = os.path.join(data_dir, "customers.csv")
    products_path = os.path.join(data_dir, "products.csv")
    orders_path = os.path.join(data_dir, "orders.csv")
    order_items_path = os.path.join(data_dir, "order_items.csv")

    for p in [customers_path, products_path, orders_path, order_items_path]:
        if not os.path.exists(p):
            errors.append(f"Missing required CSV file: {p}")
            return False, errors

    # Track IDs for FK & PK validation
    customer_ids = set()
    product_ids = set()
    order_ids = set()
    order_item_ids = set()

    # 1. Validate Customers CSV
    with open(customers_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for idx, row in enumerate(reader, start=2):
            cid = row.get("customer_id")
            if not cid:
                errors.append(f"customers.csv L{idx}: Null customer_id")
            elif cid in customer_ids:
                errors.append(f"customers.csv L{idx}: Duplicate customer_id '{cid}'")
            else:
                customer_ids.add(cid)

            if not row.get("region"):
                errors.append(f"customers.csv L{idx}: Null region for customer '{cid}'")

    # 2. Validate Products CSV
    with open(products_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for idx, row in enumerate(reader, start=2):
            pid = row.get("product_id")
            if not pid:
                errors.append(f"products.csv L{idx}: Null product_id")
            elif pid in product_ids:
                errors.append(f"products.csv L{idx}: Duplicate product_id '{pid}'")
            else:
                product_ids.add(pid)

            try:
                price = float(row.get("unit_price", -1))
                cost = float(row.get("cost_per_unit", -1))
                if price < 0:
                    errors.append(f"products.csv L{idx}: Negative unit_price for '{pid}'")
                if cost < 0:
                    errors.append(f"products.csv L{idx}: Negative cost_per_unit for '{pid}'")
            except ValueError:
                errors.append(f"products.csv L{idx}: Invalid numeric price/cost for '{pid}'")

    # 3. Validate Orders CSV
    valid_statuses = {"Completed", "Cancelled", "Returned"}
    with open(orders_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for idx, row in enumerate(reader, start=2):
            oid = row.get("order_id")
            cid = row.get("customer_id")
            status = row.get("order_status")

            if not oid:
                errors.append(f"orders.csv L{idx}: Null order_id")
            elif oid in order_ids:
                errors.append(f"orders.csv L{idx}: Duplicate order_id '{oid}'")
            else:
                order_ids.add(oid)

            if cid not in customer_ids:
                errors.append(f"orders.csv L{idx}: Invalid customer_id FK '{cid}' for order '{oid}'")

            if status not in valid_statuses:
                errors.append(f"orders.csv L{idx}: Invalid order_status '{status}' for order '{oid}'")

            try:
                discount = float(row.get("discount", 0.0))
                if not (0.0 <= discount <= 1.0):
                    errors.append(f"orders.csv L{idx}: Discount '{discount}' out of range [0, 1]")
            except ValueError:
                errors.append(f"orders.csv L{idx}: Invalid numeric discount for '{oid}'")

    # 4. Validate Order Items CSV
    with open(order_items_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for idx, row in enumerate(reader, start=2):
            item_id = row.get("order_item_id")
            oid = row.get("order_id")
            pid = row.get("product_id")

            if not item_id:
                errors.append(f"order_items.csv L{idx}: Null order_item_id")
            elif item_id in order_item_ids:
                errors.append(f"order_items.csv L{idx}: Duplicate order_item_id '{item_id}'")
            else:
                order_item_ids.add(item_id)

            if oid not in order_ids:
                errors.append(f"order_items.csv L{idx}: Invalid order_id FK '{oid}' for item '{item_id}'")

            if pid not in product_ids:
                errors.append(f"order_items.csv L{idx}: Invalid product_id FK '{pid}' for item '{item_id}'")

            try:
                qty = int(row.get("quantity", 0))
                uprice = float(row.get("unit_price", -1))
                if qty <= 0:
                    errors.append(f"order_items.csv L{idx}: Non-positive quantity '{qty}' for item '{item_id}'")
                if uprice < 0:
                    errors.append(f"order_items.csv L{idx}: Negative unit_price for item '{item_id}'")
            except ValueError:
                errors.append(f"order_items.csv L{idx}: Invalid numeric quantity/price for item '{item_id}'")

    is_valid = len(errors) == 0
    return is_valid, errors


def ingest_csv_to_db(data_dir: str, db: Session) -> dict:
    """
    Validates CSV files and loads data into PostgreSQL/SQLite tables within a single transaction.
    """
    is_valid, errors = validate_csv_data(data_dir)
    if not is_valid:
        raise ValueError(f"CSV Data Validation Failed:\n" + "\n".join(errors[:10]))

    # Clear existing data in reverse dependency order
    db.query(OrderItem).delete()
    db.query(Order).delete()
    db.query(Product).delete()
    db.query(Customer).delete()
    db.flush()

    # Load Customers
    cust_count = 0
    with open(os.path.join(data_dir, "customers.csv"), "r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            c = Customer(
                customer_id=row["customer_id"],
                customer_name=row["customer_name"],
                region=row["region"],
                customer_segment=row["customer_segment"],
                signup_date=datetime.strptime(row["signup_date"], "%Y-%m-%d").date(),
                acquisition_channel=row["acquisition_channel"]
            )
            db.add(c)
            cust_count += 1

    # Load Products
    prod_count = 0
    with open(os.path.join(data_dir, "products.csv"), "r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            p = Product(
                product_id=row["product_id"],
                product_name=row["product_name"],
                category=row["category"],
                unit_price=float(row["unit_price"]),
                cost_per_unit=float(row["cost_per_unit"])
            )
            db.add(p)
            prod_count += 1

    db.flush()

    # Load Orders
    order_count = 0
    with open(os.path.join(data_dir, "orders.csv"), "r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            o = Order(
                order_id=row["order_id"],
                customer_id=row["customer_id"],
                order_date=datetime.strptime(row["order_date"], "%Y-%m-%d").date(),
                sales_channel=row["sales_channel"],
                order_status=row["order_status"],
                discount=float(row["discount"])
            )
            db.add(o)
            order_count += 1

    db.flush()

    # Load Order Items
    item_count = 0
    with open(os.path.join(data_dir, "order_items.csv"), "r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            item = OrderItem(
                order_item_id=row["order_item_id"],
                order_id=row["order_id"],
                product_id=row["product_id"],
                quantity=int(row["quantity"]),
                unit_price=float(row["unit_price"])
            )
            db.add(item)
            item_count += 1

    db.commit()

    return {
        "status": "success",
        "customers_loaded": cust_count,
        "products_loaded": prod_count,
        "orders_loaded": order_count,
        "order_items_loaded": item_count
    }


def _neutralize_formula_cells(df: pd.DataFrame) -> pd.DataFrame:
    """
    Neutralizes spreadsheet formula injection prefixes on string/object values
    without altering numeric, boolean, or datetime columns.
    """
    for col in df.columns:
        if pd.api.types.is_string_dtype(df[col]) or df[col].dtype == object:
            df[col] = df[col].map(
                lambda v: f"'{v}" if isinstance(v, str) and v.startswith(FORMULA_PREFIXES) else v
            )
    return df


def _sanitize_dataframe_columns(df: pd.DataFrame) -> List[str]:
    raw_columns = list(df.columns)
    seen_cols = set()
    sanitized_cols: List[str] = []
    for idx, col in enumerate(raw_columns):
        col_clean = sanitize_identifier(col, default_prefix=f"col_{idx + 1}")
        unique_col = col_clean
        dup_counter = 1
        while unique_col in seen_cols:
            unique_col = f"{col_clean}_{dup_counter}"
            dup_counter += 1
        seen_cols.add(unique_col)
        sanitized_cols.append(unique_col)
    df.columns = sanitized_cols
    return sanitized_cols


def _parse_csv_with_encoding_fallback(file_bytes: bytes) -> pd.DataFrame:
    last_err: Optional[Exception] = None
    for enc in CSV_ENCODINGS:
        try:
            text_data = file_bytes.decode(enc)
            return pd.read_csv(io.StringIO(text_data))
        except UnicodeDecodeError as ude:
            last_err = ude
            continue
    raise ValueError(f"Failed to decode CSV file using supported encodings ({', '.join(CSV_ENCODINGS)}): {last_err}")


def _make_unique_uploaded_table_name(base_name: str, suffix: Optional[str] = None) -> str:
    token = uuid.uuid4().hex[:12]
    stem = f"{base_name}_{suffix}" if suffix else base_name
    clean_base = sanitize_identifier(stem, default_prefix="dataset")[:40]
    return f"uploaded_{clean_base}_{token}"[:63]


def _drop_table_safely(bind, table_name: str) -> None:
    """Drops an uploaded table ONLY if its name matches the strict uploaded_* pattern."""
    if not SAFE_UPLOADED_TABLE_RE.fullmatch(table_name):
        raise ValueError("Refusing to drop non-uploaded or invalid table identifier.")
    with bind.begin() as conn:
        conn.execute(text(f'DROP TABLE IF EXISTS "{table_name}"'))


def process_uploaded_dataset(
    file_bytes: bytes,
    filename: str,
    db: Session,
    *,
    workspace_id: Optional[str] = None,
    owner_id: Optional[str] = None,
    content_type: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Processes a dynamic user file upload (.csv, .xlsx, .xls) and ingests it into database.
    - Validates extension, MIME type, and 25 MB size limit.
    - Supports UTF-8 fallback decoding for CSV and multi-sheet ingestion for Excel (.xlsx).
    - Neutralizes spreadsheet formula injection on string values only.
    - Uses collision-resistant table names with if_exists='fail' (never overwrites tables).
    - Atomically registers DatasetRegistry row(s) when workspace_id and owner_id are provided;
      rolls back and drops newly created tables on failure.
    """
    if not file_bytes:
        raise ValueError("Uploaded file content is empty.")

    if len(file_bytes) > MAX_FILE_SIZE_BYTES:
        raise ValueError(f"File size exceeds maximum allowed limit of {MAX_FILE_SIZE_BYTES // (1024 * 1024)}MB.")

    base_name, ext = os.path.splitext(filename.strip())
    ext_lower = ext.lower()

    if ext_lower not in ALLOWED_EXTENSIONS:
        raise ValueError(
            f"Unsupported file extension '{ext}'. Supported formats are: {', '.join(sorted(ALLOWED_EXTENSIONS))}."
        )

    if content_type:
        norm_mime = content_type.split(";")[0].strip().lower()
        if norm_mime and norm_mime not in ALLOWED_MIME_TYPES.get(ext_lower, set()):
            raise ValueError(f"Unsupported MIME type '{norm_mime}' for {ext_lower} upload.")

    # Parse file into list of (sheet_name_or_none, DataFrame)
    parsed_sheets: List[Tuple[Optional[str], pd.DataFrame]] = []
    try:
        if ext_lower == ".csv":
            df = _parse_csv_with_encoding_fallback(file_bytes)
            parsed_sheets.append((None, df))
        elif ext_lower in (".xlsx", ".xls"):
            buffer = io.BytesIO(file_bytes)
            sheet_map = pd.read_excel(buffer, sheet_name=None)
            if isinstance(sheet_map, dict):
                for sheet_name, sdf in sheet_map.items():
                    if sdf is not None and not sdf.empty:
                        parsed_sheets.append((str(sheet_name)[:128], sdf))
            elif sheet_map is not None and not sheet_map.empty:
                parsed_sheets.append((None, sheet_map))
    except ValueError:
        raise
    except Exception as parse_err:
        raise ValueError(f"Failed to parse uploaded {ext_lower.upper()} file: {str(parse_err)}")

    non_empty_sheets = [(s_name, sdf) for s_name, sdf in parsed_sheets if not sdf.empty]
    if not non_empty_sheets:
        raise ValueError("Uploaded dataset contains zero rows of data.")

    fmt = ext_lower.replace(".", "")
    bind = db.get_bind()
    created_tables: List[str] = []
    results: List[Dict[str, Any]] = []
    is_multi = len(non_empty_sheets) > 1

    try:
        for s_name, sdf in non_empty_sheets:
            df_clean = sdf.copy()
            sanitized_cols = _sanitize_dataframe_columns(df_clean)
            df_clean = _neutralize_formula_cells(df_clean)

            dataset_id = f"ds_{uuid.uuid4().hex[:12]}"
            table_name = _make_unique_uploaded_table_name(base_name, s_name if is_multi else None)
            if not SAFE_UPLOADED_TABLE_RE.fullmatch(table_name):
                raise ValueError("Generated invalid table identifier.")

            df_clean.to_sql(
                name=table_name,
                con=bind,
                if_exists="fail",
                index=False,
            )
            created_tables.append(table_name)

            row_count = int(len(df_clean))
            column_count = int(len(sanitized_cols))

            if workspace_id and owner_id:
                db.add(
                    DatasetRegistry(
                        dataset_id=dataset_id,
                        workspace_id=workspace_id,
                        owner_id=owner_id,
                        table_name=table_name,
                        filename=filename,
                        sheet_name=s_name,
                        format=fmt,
                        row_count=row_count,
                        column_count=column_count,
                        columns_json=sanitized_cols,
                    )
                )

            results.append({
                "dataset_id": dataset_id,
                "filename": filename,
                "format": fmt,
                "table_name": table_name,
                "columns": sanitized_cols,
                "row_count": row_count,
                "column_count": column_count,
                "sheet_name": s_name,
                "workspace_id": workspace_id,
                "status": "loaded",
                "message": (
                    f"Dataset '{filename}' successfully ingested into table '{table_name}' "
                    f"with {row_count} rows and {column_count} columns."
                ),
            })

        db.commit()
    except Exception as db_err:
        db.rollback()
        for tbl in created_tables:
            try:
                _drop_table_safely(bind, tbl)
            except Exception:
                pass
        raise ValueError(f"Database ingestion error: {type(db_err).__name__}")

    primary = dict(results[0])
    primary["sheets"] = results if is_multi else []
    if is_multi:
        primary["message"] = (
            f"Workbook '{filename}' ingested {len(results)} non-empty sheet(s) into workspace."
        )
    return primary


def list_workspace_datasets(db: Session, workspace_id: str) -> List[Dict[str, Any]]:
    """Lists all persisted DatasetRegistry entries scoped strictly to workspace_id."""
    records = (
        db.query(DatasetRegistry)
        .filter(DatasetRegistry.workspace_id == workspace_id)
        .order_by(DatasetRegistry.created_at.desc())
        .all()
    )
    return [
        {
            "dataset_id": rec.dataset_id,
            "workspace_id": rec.workspace_id,
            "owner_id": rec.owner_id,
            "table_name": rec.table_name,
            "filename": rec.filename,
            "sheet_name": rec.sheet_name,
            "format": rec.format,
            "row_count": rec.row_count,
            "column_count": rec.column_count,
            "columns": list(rec.columns_json or []),
            "created_at": rec.created_at.isoformat() if rec.created_at else None,
        }
        for rec in records
    ]


def delete_dataset(
    db: Session,
    dataset_id: str,
    workspace_id: str,
    actor_user_id: str,
    actor_role: str,
) -> Dict[str, Any]:
    """
    Atomically deletes a workspace-scoped dataset registry entry and drops its uploaded table.
    Enforces workspace membership and owner (or ADMIN) authorization.
    """
    rec = (
        db.query(DatasetRegistry)
        .filter(
            DatasetRegistry.dataset_id == dataset_id,
            DatasetRegistry.workspace_id == workspace_id,
        )
        .first()
    )
    if not rec:
        raise LookupError(f"Dataset '{dataset_id}' not found in active workspace.")

    if actor_role != "ADMIN" and rec.owner_id != actor_user_id:
        raise PermissionError("Unauthorized: Cannot delete a dataset owned by another user.")

    table_name = rec.table_name
    if not SAFE_UPLOADED_TABLE_RE.fullmatch(table_name):
        raise ValueError("Refusing to drop invalid or protected table.")

    bind = db.get_bind()
    try:
        db.delete(rec)
        db.commit()
    except Exception:
        db.rollback()
        raise

    _drop_table_safely(bind, table_name)
    return {"status": "deleted", "dataset_id": dataset_id, "table_name": table_name}

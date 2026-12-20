import os
from datetime import date

from flask import Flask, request, jsonify, g

from cache import product_cache
from db import engine
from user_repository import user_repository
from product_repository import product_repository
from invoice_repository import invoice_repository
from contact_repository import contact_repository
from login_history_repository import login_history_repository
from jwt_manager import jwt_manager
from auth_decorators import jwt_required, roles_required

app = Flask("fruit-store-service")


@app.errorhandler(500)
def internal_server_error(error):
    # Flask already logs the original traceback before calling this handler;
    # the client only gets a generic JSON body, never internal details.
    return jsonify(error="Internal server error"), 500


def serialize_product(product):
    return {
        "id": product.id,
        "name": product.name,
        "price": product.price,
        "entry_date": product.entry_date.isoformat(),
        "quantity": product.quantity,
    }


def serialize_invoice(invoice):
    return {
        "id": invoice.id,
        "product_id": invoice.product_id,
        "quantity": invoice.quantity,
        "unit_price": invoice.unit_price,
        "total": invoice.total,
        "created_at": invoice.created_at.isoformat(),
    }


def serialize_contact(contact):
    return {
        "id": contact.id,
        "user_id": contact.user_id,
        "name": contact.name,
        "phone": contact.phone,
        "email": contact.email,
    }


def serialize_login_history(entry):
    return {
        "id": entry.id,
        "user_id": entry.user_id,
        "username": entry.username,
        "ip_address": entry.ip_address,
        "successful": entry.successful,
        "created_at": entry.created_at.isoformat(),
    }


@app.route("/liveness")
def liveness():
    return jsonify(message="Service is running")


# ---------------------------------------------------------------------------
# Auth endpoints
# ---------------------------------------------------------------------------

@app.route("/register", methods=["POST"])
def register():
    data = request.get_json(silent=True)
    if data is None:
        return jsonify(error="Request body must be valid JSON"), 400

    username = data.get("username")
    password = data.get("password")

    if username is None or password is None:
        return jsonify(error="Username and password are required"), 400

    if user_repository.get_by_username(username) is not None:
        return jsonify(error="Username is already taken"), 400

    # Public registration always creates a regular user; admins are seeded separately
    new_user = user_repository.create(username, password, role="user")
    access_token, refresh_token = jwt_manager.generate_tokens(new_user.id)
    return jsonify(access_token=access_token, refresh_token=refresh_token), 201


@app.route("/login", methods=["POST"])
def login():
    data = request.get_json(silent=True)
    if data is None:
        return jsonify(error="Request body must be valid JSON"), 400

    username = data.get("username")
    password = data.get("password")

    if username is None or password is None:
        return jsonify(error="Username and password are required"), 400

    ip_address = request.remote_addr or "0.0.0.0"
    user = user_repository.get_by_credentials(username, password)
    if user is None:
        login_history_repository.create(username=username, ip_address=ip_address, successful=False)
        return jsonify(error="Invalid username or password"), 401

    login_history_repository.create(
        username=username, ip_address=ip_address, successful=True, user_id=user.id
    )
    access_token, refresh_token = jwt_manager.generate_tokens(user.id)
    return jsonify(access_token=access_token, refresh_token=refresh_token)


@app.route("/me")
@jwt_required
def me():
    user = g.current_user
    return jsonify(id=user.id, username=user.username, role=user.role)


@app.route("/refresh-token", methods=["POST"])
def refresh():
    data = request.get_json(silent=True)
    if data is None:
        return jsonify(error="Request body must be valid JSON"), 400

    refresh_token = data.get("refresh_token")
    if refresh_token is None:
        return jsonify(error="Refresh token is required"), 400

    decoded = jwt_manager.decode_token(refresh_token, "refresh")
    if decoded is None:
        return jsonify(error="Invalid or expired refresh token"), 401

    user = user_repository.get_by_id(decoded["id"])
    if user is None:
        return jsonify(error="User not found"), 404

    access_token, new_refresh_token = jwt_manager.generate_tokens(user.id)
    return jsonify(access_token=access_token, refresh_token=new_refresh_token)


# ---------------------------------------------------------------------------
# Product endpoints (admin only)
# ---------------------------------------------------------------------------

@app.route("/products", methods=["POST"])
@roles_required("admin")
def create_product():
    data = request.get_json(silent=True)
    if data is None:
        return jsonify(error="Request body must be valid JSON"), 400

    name = data.get("name")
    price = data.get("price")
    entry_date = data.get("entry_date")
    quantity = data.get("quantity")

    if name is None or price is None or entry_date is None or quantity is None:
        return jsonify(error="name, price, entry_date and quantity are required"), 400

    try:
        price = float(price)
        quantity = int(quantity)
        parsed_entry_date = date.fromisoformat(entry_date)
    except (TypeError, ValueError):
        return jsonify(error="Invalid price, quantity or entry_date (expected YYYY-MM-DD)"), 400

    if price < 0 or quantity < 0:
        return jsonify(error="price and quantity must not be negative"), 400

    new_product = product_repository.create(name, price, parsed_entry_date, quantity)
    # A new product doesn't invalidate any single product's cache entry,
    # but it does make the cached "all products" list stale.
    product_cache.delete_list()
    return jsonify(serialize_product(new_product)), 201


@app.route("/products", methods=["GET"])
@roles_required("admin")
def get_products():
    cached_products = product_cache.get_list()
    if cached_products is not None:
        return jsonify(cached_products)

    products = product_repository.get_all()
    serialized_products = [serialize_product(product) for product in products]
    product_cache.set_list(serialized_products)
    return jsonify(serialized_products)


@app.route("/products/<int:product_id>", methods=["GET"])
@roles_required("admin")
def get_product(product_id):
    cached_product = product_cache.get(product_id)
    if cached_product is not None:
        return jsonify(cached_product)

    product = product_repository.get_by_id(product_id)
    if product is None:
        return jsonify(error="Product not found"), 404

    serialized_product = serialize_product(product)
    product_cache.set(product_id, serialized_product)
    return jsonify(serialized_product)


@app.route("/products/<int:product_id>", methods=["PUT"])
@roles_required("admin")
def update_product(product_id):
    product = product_repository.get_by_id(product_id)
    if product is None:
        return jsonify(error="Product not found"), 404

    data = request.get_json(silent=True)
    if data is None:
        return jsonify(error="Request body must be valid JSON"), 400

    fields = {}

    if "name" in data:
        if data["name"] is None:
            return jsonify(error="name must not be null"), 400
        fields["name"] = data["name"]

    if "price" in data:
        try:
            fields["price"] = float(data["price"])
        except (TypeError, ValueError):
            return jsonify(error="Invalid price"), 400
        if fields["price"] < 0:
            return jsonify(error="price must not be negative"), 400

    if "entry_date" in data:
        try:
            fields["entry_date"] = date.fromisoformat(data["entry_date"])
        except (TypeError, ValueError):
            return jsonify(error="Invalid entry_date (expected YYYY-MM-DD)"), 400

    if "quantity" in data:
        try:
            fields["quantity"] = int(data["quantity"])
        except (TypeError, ValueError):
            return jsonify(error="Invalid quantity"), 400
        if fields["quantity"] < 0:
            return jsonify(error="quantity must not be negative"), 400

    if not fields:
        return jsonify(error="No valid fields to update"), 400

    updated_product = product_repository.update(product_id, **fields)
    # Only this product's own cache entry goes stale; other products'
    # cached entries are untouched. The list cache is invalidated too,
    # since it embeds a copy of this product's data.
    product_cache.invalidate(product_id)
    return jsonify(serialize_product(updated_product))


@app.route("/products/<int:product_id>", methods=["DELETE"])
@roles_required("admin")
def delete_product(product_id):
    product = product_repository.get_by_id(product_id)
    if product is None:
        return jsonify(error="Product not found"), 404

    product_repository.delete(product_id)
    product_cache.invalidate(product_id)
    return "", 204


# ---------------------------------------------------------------------------
# Purchases and invoices (any authenticated user)
# ---------------------------------------------------------------------------

@app.route("/products/<int:product_id>/purchase", methods=["POST"])
@jwt_required
def purchase_product(product_id):
    product = product_repository.get_by_id(product_id)
    if product is None:
        return jsonify(error="Product not found"), 404

    data = request.get_json(silent=True) or {}
    quantity = data.get("quantity", 1)

    try:
        quantity = int(quantity)
    except (TypeError, ValueError):
        return jsonify(error="Invalid quantity"), 400

    if quantity <= 0:
        return jsonify(error="Quantity must be greater than zero"), 400

    total = product.price * quantity

    # The stock decrement and the invoice creation run inside one DB
    # transaction: if either step fails, both are rolled back together, so
    # stock is never debited without a matching invoice.
    with engine.begin() as conn:
        # The availability check and the decrement happen atomically in the
        # DB, so two concurrent purchases can't both oversell the same stock.
        decremented = product_repository.decrease_stock(product_id, quantity, conn=conn)
        if decremented is None:
            return jsonify(error="Not enough stock available"), 400

        new_invoice = invoice_repository.create(
            user_id=g.current_user.id,
            product_id=product.id,
            quantity=quantity,
            unit_price=product.price,
            total=total,
            conn=conn,
        )

    # A purchase changes the product's quantity, so it must invalidate the
    # same cache entries as any other update to that product.
    product_cache.invalidate(product_id)
    return jsonify(serialize_invoice(new_invoice)), 201


@app.route("/invoices", methods=["GET"])
@jwt_required
def get_invoices():
    # Always scoped to the authenticated user; never filterable by an external id
    invoices = invoice_repository.get_by_user_id(g.current_user.id)
    return jsonify([serialize_invoice(invoice) for invoice in invoices])


# ---------------------------------------------------------------------------
# Contacts (admin: all users' contacts, user: only their own)
# ---------------------------------------------------------------------------

def _is_owner_or_admin(contact):
    return g.current_user.role == "admin" or contact.user_id == g.current_user.id


@app.route("/contacts", methods=["POST"])
@jwt_required
def create_contact():
    data = request.get_json(silent=True)
    if data is None:
        return jsonify(error="Request body must be valid JSON"), 400

    name = data.get("name")
    phone = data.get("phone")
    email = data.get("email")

    if name is None or phone is None or email is None:
        return jsonify(error="name, phone and email are required"), 400

    new_contact = contact_repository.create(g.current_user.id, name, phone, email)
    return jsonify(serialize_contact(new_contact)), 201


@app.route("/contacts", methods=["GET"])
@jwt_required
def get_contacts():
    if g.current_user.role == "admin":
        contacts = contact_repository.get_all()
    else:
        contacts = contact_repository.get_by_user_id(g.current_user.id)

    return jsonify([serialize_contact(contact) for contact in contacts])


@app.route("/contacts/<int:contact_id>", methods=["GET"])
@jwt_required
def get_contact(contact_id):
    contact = contact_repository.get_by_id(contact_id)
    if contact is None:
        return jsonify(error="Contact not found"), 404

    if not _is_owner_or_admin(contact):
        return jsonify(error="You don't have permission to access this resource"), 403

    return jsonify(serialize_contact(contact))


@app.route("/contacts/<int:contact_id>", methods=["PUT"])
@jwt_required
def update_contact(contact_id):
    contact = contact_repository.get_by_id(contact_id)
    if contact is None:
        return jsonify(error="Contact not found"), 404

    if not _is_owner_or_admin(contact):
        return jsonify(error="You don't have permission to access this resource"), 403

    data = request.get_json(silent=True)
    if data is None:
        return jsonify(error="Request body must be valid JSON"), 400

    fields = {}
    if "name" in data:
        if data["name"] is None:
            return jsonify(error="name must not be null"), 400
        fields["name"] = data["name"]
    if "phone" in data:
        if data["phone"] is None:
            return jsonify(error="phone must not be null"), 400
        fields["phone"] = data["phone"]
    if "email" in data:
        if data["email"] is None:
            return jsonify(error="email must not be null"), 400
        fields["email"] = data["email"]

    if not fields:
        return jsonify(error="No valid fields to update"), 400

    updated_contact = contact_repository.update(contact_id, **fields)
    return jsonify(serialize_contact(updated_contact))


@app.route("/contacts/<int:contact_id>", methods=["DELETE"])
@jwt_required
def delete_contact(contact_id):
    contact = contact_repository.get_by_id(contact_id)
    if contact is None:
        return jsonify(error="Contact not found"), 404

    if not _is_owner_or_admin(contact):
        return jsonify(error="You don't have permission to access this resource"), 403

    contact_repository.delete(contact_id)
    return "", 204


# ---------------------------------------------------------------------------
# Login history (admin only)
# ---------------------------------------------------------------------------

@app.route("/login-history", methods=["GET"])
@roles_required("admin")
def get_login_history():
    user_id = request.args.get("user_id")

    if user_id is not None:
        try:
            user_id = int(user_id)
        except ValueError:
            return jsonify(error="Invalid user_id"), 400
        history = login_history_repository.get_by_user_id(user_id)
    else:
        history = login_history_repository.get_all()

    return jsonify([serialize_login_history(entry) for entry in history])


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")

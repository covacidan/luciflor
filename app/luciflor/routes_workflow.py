"""Steps 2-5 of the "Comandă nouă" workflow, and editing / deleting an order's works on its page.

Every step can be opened from the breadcrumbs, in any order. Order.workflow_step records the
furthest step reached, so an unfinished order can be continued from the order page. Works can
also be added, changed or deleted from the order page.
"""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from . import auth
from .db import get_db
from .models import WORKFLOW_DONE, Material, Order, OrderWork, WorkKind
from .routes_public import parse_client_form
from .web import clean, flash, form_bool, render, verify_csrf

router = APIRouter()
csrf = [Depends(verify_csrf)]

PAGE_REFERENCE_MAX_LEN = 100


def get_order(db: Session, order_id: int) -> Order | None:
    return db.get(Order, order_id)


def not_found(request: Request):
    return render(request, "error.html", status_code=404, title="Pagină inexistentă",
                  message="Comanda sau pasul căutat nu există.")


def work_form(work: OrderWork | None) -> dict:
    """Form values for an existing work (or an empty form)."""
    if not work:
        return {}
    return {
        "details": work.details or "",
        "cripte": work.cripte,
        "suprastructura": work.suprastructura,
        "material": work.material.value if work.material else "",
        "page_reference": work.page_reference or "",
        "paid": "" if work.paid is None else ("da" if work.paid else "nu"),
    }


def parse_work_form(kind: WorkKind, data) -> tuple[dict, dict, dict]:
    """Validate a submitted work form. Returns (form for re-display, errors, values to store)."""
    form = {"details": clean(data.get("details"))}
    errors: dict[str, str] = {}
    values: dict = {"details": form["details"] or None}

    if kind == WorkKind.lucrari_funerare:
        form["cripte"] = bool(data.get("cripte"))
        form["suprastructura"] = bool(data.get("suprastructura"))
        form["material"] = clean(data.get("material"))
        material = None
        if form["suprastructura"]:
            material = next((m for m in Material if m.value == form["material"]), None)
            if not material:
                errors["material"] = "Alegeți materialul suprastructurii."
        if not form["cripte"] and not form["suprastructura"]:
            errors["lucrare"] = "Alegeți cripte și/sau suprastructură."
        values.update(cripte=form["cripte"], suprastructura=form["suprastructura"], material=material)

    elif kind == WorkKind.gravuri_funerare:
        form["page_reference"] = clean(data.get("page_reference"))
        form["paid"] = clean(data.get("paid"))
        if len(form["page_reference"]) > PAGE_REFERENCE_MAX_LEN:
            errors["page_reference"] = f"Maximum {PAGE_REFERENCE_MAX_LEN} de caractere."
        paid = form_bool(form["paid"])
        if paid is None:
            errors["paid"] = "Alegeți Achitat sau Neachitat."
        values.update(page_reference=form["page_reference"] or None, paid=paid)

    return form, errors, values


def save_work(db: Session, order: Order, kind: WorkKind, values: dict, username: str) -> OrderWork:
    work = order.works_by_kind.get(kind)
    if not work:
        work = OrderWork(order=order, kind=kind, created_by=username)
        db.add(work)
    for key, value in values.items():
        setattr(work, key, value)
    return work


def step_url(order: Order, kind: WorkKind | None) -> str:
    return f"/comenzi/{order.id}/pas/{kind.slug}" if kind else f"/comenzi/{order.id}/pas/final"


def next_kind(kind: WorkKind) -> WorkKind | None:
    kinds = list(WorkKind)
    i = kinds.index(kind)
    return kinds[i + 1] if i + 1 < len(kinds) else None


def render_step(request: Request, order: Order, kind: WorkKind, form: dict, errors: dict, status_code: int = 200):
    nxt = next_kind(kind)
    return render(request, "comanda_pas.html", status_code=status_code, order=order, kind=kind,
                  form=form, errors=errors,
                  skip_url=step_url(order, nxt), is_last=nxt is None)


# ------------------------------------------------------------ workflow ----

@router.get("/comenzi/{order_id}/pas/final")
def workflow_finish(order_id: int, request: Request, db: Session = Depends(get_db), user=Depends(auth.require_user)):
    order = get_order(db, order_id)
    if not order:
        return not_found(request)
    if not order.workflow_done:
        order.workflow_step = WORKFLOW_DONE
        db.commit()
        flash(request, f"Comanda {order.number} a fost completată.")
    return RedirectResponse(f"/comenzi/{order.id}", status_code=303)


@router.get("/comenzi/{order_id}/pas/client")
def workflow_client(order_id: int, request: Request, db: Session = Depends(get_db), user=Depends(auth.require_user)):
    order = get_order(db, order_id)
    if not order:
        return not_found(request)
    form = {
        "client_name": order.client_name,
        "client_phone": order.client_phone,
        "client_address": order.client_address,
        "invoice_required": "da" if order.invoice_required else "nu",
        "invoice_paid": "da" if order.invoice_paid else "nu",
    }
    return render(request, "comanda_noua.html", form=form, errors={}, step=1, order=order)


@router.post("/comenzi/{order_id}/pas/client", dependencies=csrf)
async def workflow_client_submit(order_id: int, request: Request, db: Session = Depends(get_db),
                                 user=Depends(auth.require_user)):
    order = get_order(db, order_id)
    if not order:
        return not_found(request)
    form, errors, values = parse_client_form(await request.form())
    if errors:
        return render(request, "comanda_noua.html", form=form, errors=errors, step=1, order=order, status_code=422)
    for key, value in values.items():
        setattr(order, key, value)
    db.commit()
    flash(request, "Datele clientului au fost salvate.")
    return RedirectResponse(step_url(order, WorkKind.lucrari_funerare), status_code=303)


@router.get("/comenzi/{order_id}/pas/{slug}")
def workflow_step(order_id: int, slug: str, request: Request, db: Session = Depends(get_db),
                  user=Depends(auth.require_user)):
    order = get_order(db, order_id)
    kind = WorkKind.from_slug(slug)
    if not order or not kind:
        return not_found(request)
    if kind.step > order.workflow_step:
        order.workflow_step = kind.step
        db.commit()
    return render_step(request, order, kind, work_form(order.works_by_kind.get(kind)), {})


@router.post("/comenzi/{order_id}/pas/{slug}", dependencies=csrf)
async def workflow_step_submit(order_id: int, slug: str, request: Request, db: Session = Depends(get_db),
                               user=Depends(auth.require_user)):
    order = get_order(db, order_id)
    kind = WorkKind.from_slug(slug)
    if not order or not kind:
        return not_found(request)
    form, errors, values = parse_work_form(kind, await request.form())
    if errors:
        return render_step(request, order, kind, form, errors, status_code=422)

    save_work(db, order, kind, values, user["username"])
    nxt = next_kind(kind)
    order.workflow_step = max(order.workflow_step, nxt.step if nxt else WORKFLOW_DONE)
    db.commit()
    if nxt:
        flash(request, f"{kind.label}: salvat.")
        return RedirectResponse(step_url(order, nxt), status_code=303)
    flash(request, f"{kind.label}: salvat. Comanda {order.number} a fost completată.")
    return RedirectResponse(f"/comenzi/{order.id}", status_code=303)


# ------------------------------------------------- edit on order page ----

@router.get("/comenzi/{order_id}/lucrari/{slug}")
def work_edit(order_id: int, slug: str, request: Request, db: Session = Depends(get_db),
              user=Depends(auth.require_user)):
    order = get_order(db, order_id)
    kind = WorkKind.from_slug(slug)
    if not order or not kind:
        return not_found(request)
    work = order.works_by_kind.get(kind)
    return render(request, "lucrare_form.html", order=order, kind=kind, work=work, form=work_form(work),
                  errors={})


@router.post("/comenzi/{order_id}/lucrari/{slug}", dependencies=csrf)
async def work_edit_submit(order_id: int, slug: str, request: Request, db: Session = Depends(get_db),
                           user=Depends(auth.require_user)):
    order = get_order(db, order_id)
    kind = WorkKind.from_slug(slug)
    if not order or not kind:
        return not_found(request)
    form, errors, values = parse_work_form(kind, await request.form())
    if errors:
        return render(request, "lucrare_form.html", status_code=422, order=order, kind=kind,
                      work=order.works_by_kind.get(kind), form=form, errors=errors)
    existed = kind in order.works_by_kind
    save_work(db, order, kind, values, user["username"])
    db.commit()
    flash(request, f"{kind.label}: {'modificat' if existed else 'adăugat'}.")
    return RedirectResponse(f"/comenzi/{order.id}#{kind.slug}", status_code=303)


@router.post("/comenzi/{order_id}/lucrari/{slug}/sterge", dependencies=csrf)
def work_delete(order_id: int, slug: str, request: Request, db: Session = Depends(get_db),
                user=Depends(auth.require_user)):
    order = get_order(db, order_id)
    kind = WorkKind.from_slug(slug)
    if not order or not kind:
        return not_found(request)
    work = order.works_by_kind.get(kind)
    if work:
        db.delete(work)
        db.commit()
        flash(request, f"{kind.label}: șters.")
    return RedirectResponse(f"/comenzi/{order.id}", status_code=303)

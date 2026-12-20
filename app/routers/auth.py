from fastapi import APIRouter, Depends, HTTPException, Request, Form, Response, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session
from datetime import timedelta, datetime
import os
import hmac
from jose import jwt, JWTError

from ..database import get_db
from ..storage import one
from ..models import User, LoginOTP
from ..services.otp import issue_code, consume_code, OTPError, token_hash, resend_wait
from ..services.auth import verify_password, get_password_hash, create_access_token, SECRET_KEY, ALGORITHM, ACCESS_TOKEN_EXPIRE_MINUTES, secure_cookie

router = APIRouter(tags=["auth"])

templates_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "templates")
templates = Jinja2Templates(directory=templates_dir)

def get_current_user(request: Request, db: Session = Depends(get_db)):
    token = request.cookies.get("access_token")
    if not token:
        return None
    try:
        # Check for Bearer prefix and strip it if exists, but we set it directly as token
        if token.startswith("Bearer "):
            token = token[7:]
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM],
                             options={"require_exp": True, "require_iat": True})
        email: str = payload.get("sub")
        if email is None:
            return None
    except JWTError:
        return None
    user = one(db, User, email=email)
    if user and payload.get("ver", 0) != (getattr(user, "auth_version", 0) or 0):
        return None
    return user

@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request, password_reset: bool = False, db: Session = Depends(get_db)):
    if get_current_user(request, db):
        return RedirectResponse(url="/dashboard", status_code=303)
    return templates.TemplateResponse(request=request, name="auth.html", context={
        "mode": "login",
        "message": "Your password was reset. Please log in with your new password." if password_reset else None,
    })

@router.get("/register", response_class=HTMLResponse)
def register_page(request: Request, db: Session = Depends(get_db)):
    if get_current_user(request, db):
        return RedirectResponse(url="/dashboard", status_code=303)
    return templates.TemplateResponse(request=request, name="auth.html", context={"mode": "register"})

@router.post("/login")
def login(
    request: Request,
    response: Response,
    email: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db)
):
    user = one(db, User, email=email)
    if not user or not verify_password(password, user.hashed_password):
        return templates.TemplateResponse(request=request, name="auth.html", context={
            "mode": "login", 
            "error": "Incorrect email or password"
        })
    if getattr(user, "verified", True) is False:
        return templates.TemplateResponse(request=request, name="auth.html", context={
            "mode": "login",
            "error": "Your registration is not verified. Complete email verification first."
        })

    access_token = create_access_token(
        data={"sub": user.email, "ver": getattr(user, "auth_version", 0) or 0},
        expires_delta=timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES))
    result = RedirectResponse(url="/dashboard", status_code=303)
    result.set_cookie("access_token", access_token, httponly=True, samesite="lax",
                      secure=secure_cookie(request), max_age=ACCESS_TOKEN_EXPIRE_MINUTES * 60)
    result.delete_cookie("login_challenge", path="/login")
    return result


def verification_page(request, error=None, message=None, status_code=200, db=None):
    challenge = request.cookies.get("login_challenge")
    if not challenge:
        return RedirectResponse("/login", status_code=303)
    pending = one(db, LoginOTP, token_hash=token_hash(challenge)) if db else None
    response = templates.TemplateResponse(request=request, name="verify_otp.html", status_code=status_code,
                                         context={"challenge": challenge, "error": error, "message": message, "retry_after": resend_wait(pending)})
    response.headers["Cache-Control"] = "no-store"
    return response


def check_challenge(request, challenge):
    cookie = request.cookies.get("login_challenge", "")
    if not cookie or not hmac.compare_digest(cookie, challenge):
        raise HTTPException(403, "Login request expired. Please sign in again.")
    return cookie


@router.get("/login/verify", response_class=HTMLResponse)
def otp_page(request: Request, db: Session = Depends(get_db)):
    return verification_page(request, db=db)


@router.post("/login/verify")
def verify_otp(request: Request, code: str = Form(..., max_length=6),
               challenge: str = Form(..., max_length=128), db: Session = Depends(get_db)):
    token = check_challenge(request, challenge)
    try:
        user_id = consume_code(db, token, code.strip())
    except OTPError as exc:
        return verification_page(request, error=str(exc), status_code=400, db=db)
    user = db.get(User, user_id)
    if not user:
        return RedirectResponse("/login", status_code=303)
    user.verified = True
    db.commit()
    access_token = create_access_token(
        data={"sub": user.email, "ver": getattr(user, "auth_version", 0) or 0},
        expires_delta=timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES))
    result = RedirectResponse(url="/dashboard", status_code=303)
    result.set_cookie("access_token", access_token, httponly=True, samesite="lax",
                      secure=secure_cookie(request), max_age=ACCESS_TOKEN_EXPIRE_MINUTES * 60)
    result.delete_cookie("login_challenge", path="/login")
    return result


@router.post("/login/resend")
def resend_otp(request: Request, challenge: str = Form(..., max_length=128),
               db: Session = Depends(get_db)):
    from ..models import LoginOTP
    from ..services.otp import token_hash
    token = check_challenge(request, challenge)
    pending = one(db, LoginOTP, token_hash=token_hash(token))
    user = db.get(User, pending.user_id) if pending else None
    if not user:
        return RedirectResponse("/login", status_code=303)
    try:
        issue_code(db, user, existing_token=token)
    except OTPError as exc:
        return verification_page(request, error=str(exc), status_code=429, db=db)
    return verification_page(request, message="A new code was sent. Only the latest code will work.", db=db)


@router.post("/register")
def register(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db)
):
    user = one(db, User, email=email)
    if user and getattr(user, "verified", True) is not False:
        return templates.TemplateResponse(request=request, name="auth.html", context={
            "mode": "register", 
            "error": "Email already registered"
        })

    if user:
        pending_user = user
        pending_user.hashed_password = get_password_hash(password)
    else:
        hashed_password = get_password_hash(password)
        pending_user = User(email=email, hashed_password=hashed_password, verified=False, auth_version=0)
        db.add(pending_user)
        db.commit()
    try:
        challenge = issue_code(db, pending_user, purpose="registration")
    except OTPError as exc:
        return templates.TemplateResponse(request=request, name="auth.html", status_code=429,
                                          context={"mode": "register", "error": str(exc), "retry_after": exc.retry_after})
    result = RedirectResponse(url="/login/verify", status_code=303)
    result.set_cookie("login_challenge", challenge, httponly=True, samesite="strict",
                      secure=secure_cookie(request), max_age=3600, path="/login")
    return result


@router.get("/forgot-password", response_class=HTMLResponse)
def forgot_password_page(request: Request):
    return templates.TemplateResponse(request=request, name="forgot_password.html", context={})


@router.post("/forgot-password")
def request_password_reset(
    request: Request,
    email: str = Form(...),
    db: Session = Depends(get_db),
):
    user = one(db, User, email=email)
    if not user or getattr(user, "verified", True) is False:
        return templates.TemplateResponse(
            request=request,
            name="forgot_password.html",
            context={"message": "If that verified account exists, we sent a password reset code."},
        )

    try:
        challenge = issue_code(db, user, purpose="password_reset")
    except OTPError as exc:
        return templates.TemplateResponse(
            request=request,
            name="forgot_password.html",
            status_code=429,
            context={"error": str(exc)},
        )

    result = RedirectResponse(url="/forgot-password/reset", status_code=303)
    result.set_cookie(
        "password_reset_challenge",
        challenge,
        httponly=True,
        samesite="strict",
        secure=secure_cookie(request),
        max_age=3600,
        path="/forgot-password",
    )
    return result


def password_reset_page(request, *, challenge, error=None, message=None, status_code=200):
    response = templates.TemplateResponse(
        request=request,
        name="forgot_password.html",
        status_code=status_code,
        context={"challenge": challenge, "error": error, "message": message},
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@router.get("/forgot-password/reset", response_class=HTMLResponse)
def reset_password_page(request: Request):
    challenge = request.cookies.get("password_reset_challenge")
    if not challenge:
        return RedirectResponse("/forgot-password", status_code=303)
    return password_reset_page(request, challenge=challenge)


@router.post("/forgot-password/reset")
def reset_password(
    request: Request,
    code: str = Form(..., min_length=6, max_length=6),
    challenge: str = Form(..., max_length=128),
    new_password: str = Form(..., min_length=8, max_length=128),
    db: Session = Depends(get_db),
):
    cookie_challenge = request.cookies.get("password_reset_challenge", "")
    if not cookie_challenge or not hmac.compare_digest(cookie_challenge, challenge):
        raise HTTPException(403, "Password reset request expired. Please request a new code.")
    try:
        user_id = consume_code(db, challenge, code.strip(), purpose="password_reset")
    except OTPError as exc:
        return password_reset_page(request, challenge=challenge, error=str(exc), status_code=400)

    user = db.get(User, user_id)
    if not user or getattr(user, "verified", True) is False:
        return RedirectResponse("/login", status_code=303)
    user.hashed_password = get_password_hash(new_password)
    user.auth_version = (getattr(user, "auth_version", 0) or 0) + 1
    db.commit()
    result = RedirectResponse("/login?password_reset=1", status_code=303)
    result.delete_cookie("password_reset_challenge", path="/forgot-password")
    result.delete_cookie("access_token")
    return result


@router.get("/logout", response_class=HTMLResponse)
def logout_page(request: Request):
    return templates.TemplateResponse(request=request, name="logout.html", context={})


@router.post("/logout")
def logout(request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if user:
        # Revoke existing sessions, including copies of the current browser token.
        user.auth_version = (user.auth_version or 0) + 1
        db.commit()
    redirect_response = RedirectResponse(url="/", status_code=status.HTTP_302_FOUND)
    redirect_response.delete_cookie("access_token")
    redirect_response.delete_cookie("login_challenge", path="/login")
    redirect_response.delete_cookie("password_reset_challenge", path="/forgot-password")
    return redirect_response

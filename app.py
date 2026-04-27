from __future__ import annotations

from datetime import datetime, timedelta, timezone
import base64
import math
import os
import re
import secrets

from flask import Flask, flash, g, jsonify, redirect, render_template, request, session, url_for
from markdown import markdown
from sqlalchemy import func, or_, select, text
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

from config import AI_SUGGESTION_INTERVAL_SECONDS, ARTICLES_PER_PAGE, DEBUG, SECRET_KEY, SIGNUP_CODE_PREFIX
from db import SessionLocal, engine
from models import Article, Author, Base, Category, PortalUser, SignupInviteCode, Tag
from services.groq_service import GroqServiceError, GroqSuggestionService


def create_app() -> Flask:
    app = Flask(__name__)
    app.secret_key = SECRET_KEY

    ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "webp", "avif"}

    def allowed_file(filename: str) -> bool:
        return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS

    def save_upload(file) -> str | None:
        if file and allowed_file(file.filename):
            ext = file.filename.rsplit(".", 1)[1].lower()
            mime_type = f"image/{'jpeg' if ext == 'jpg' else ext}"
            try:
                encoded = base64.b64encode(file.read()).decode("utf-8")
                return f"data:{mime_type};base64,{encoded}"
            except Exception:
                return None
        return None

    @app.template_filter("dateformat")
    def dateformat_filter(value, fmt="%b %d, %Y"):
        if value is None:
            return ""
        if hasattr(value, "strftime"):
            return value.strftime(fmt)
        return str(value)

    @app.template_filter("render_markdown")
    def render_markdown_filter(text: str) -> str:
        if not text:
            return ""
        return markdown(text, extensions=["extra", "codehilite", "toc"])

    @app.before_request
    def open_db_session() -> None:
        g.db = SessionLocal()
        g.current_user = None
        user_id = session.get("user_id")
        if user_id:
            g.current_user = g.db.get(PortalUser, user_id)

    @app.teardown_request
    def close_db_session(exc) -> None:
        db = g.pop("db", None)
        if db is None:
            return
        if exc:
            db.rollback()
        db.close()

    def login_required():
        if not g.current_user:
            flash("Please log in first.", "warning")
            return redirect(url_for("login"))
        return None

    def admin_required():
        auth_check = login_required()
        if auth_check:
            return auth_check
        if g.current_user.role != "admin":
            flash("Admin access is required for this action.", "danger")
            return redirect(url_for("dashboard"))
        return None

    def slugify(value: str) -> str:
        slug = re.sub(r"[^a-zA-Z0-9\s-]", "", value).strip().lower()
        slug = re.sub(r"[\s_-]+", "-", slug)
        return slug or f"untitled-{secrets.token_hex(3)}"

    def unique_article_slug(title: str, article_id: int | None = None) -> str:
        base = slugify(title)
        slug = base
        counter = 2
        while True:
            stmt = select(Article).where(Article.slug == slug)
            if article_id is not None:
                stmt = stmt.where(Article.id != article_id)
            found = g.db.execute(stmt).scalar_one_or_none()
            if not found:
                return slug
            slug = f"{base}-{counter}"
            counter += 1

    def parse_tags(raw_tags: str) -> list[Tag]:
        tags = []
        seen = set()
        for part in (raw_tags or "").split(","):
            name = part.strip()
            if not name:
                continue
            lower = name.lower()
            if lower in seen:
                continue
            seen.add(lower)
            tag_slug = slugify(name)
            existing = g.db.execute(select(Tag).where(Tag.slug == tag_slug)).scalar_one_or_none()
            if existing:
                tags.append(existing)
                continue
            tag = Tag(name=name, slug=tag_slug)
            g.db.add(tag)
            tags.append(tag)
        return tags

    def can_edit_article(article: Article) -> bool:
        if g.current_user is None:
            return False
        if g.current_user.role == "admin":
            return True
        return g.current_user.author_id == article.author_id

    def validate_invite_or_none(code: str) -> SignupInviteCode | None:
        if not code:
            return None
        invite = g.db.execute(select(SignupInviteCode).where(SignupInviteCode.code == code)).scalar_one_or_none()
        if not invite:
            return None
        now = datetime.now(timezone.utc)
        if not invite.is_active or invite.used_at is not None:
            return None
        if invite.expires_at and invite.expires_at < now:
            return None
        return invite

    def generate_unique_invite_code() -> str:
        while True:
            candidate = f"{SIGNUP_CODE_PREFIX}-{secrets.token_hex(4).upper()}"
            exists = g.db.execute(
                select(SignupInviteCode.id).where(SignupInviteCode.code == candidate)
            ).scalar_one_or_none()
            if not exists:
                return candidate

    @app.route("/")
    def home():
        if not g.current_user:
            return redirect(url_for("login"))
        return redirect(url_for("dashboard"))

    @app.route("/setup-admin", methods=["GET", "POST"])
    def setup_admin():
        existing_admin = g.db.execute(select(PortalUser).where(PortalUser.role == "admin")).scalar_one_or_none()
        if existing_admin:
            flash("Admin already exists. Please log in.", "info")
            return redirect(url_for("login"))

        if request.method == "POST":
            name = request.form.get("name", "").strip()
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")

            if not name or not email or len(password) < 8:
                flash("Provide name, email, and a password with at least 8 chars.", "danger")
                return render_template("setup_admin.html")

            exists = g.db.execute(select(PortalUser).where(PortalUser.email == email)).scalar_one_or_none()
            if exists:
                flash("Email already used.", "danger")
                return render_template("setup_admin.html")

            avatar_url = request.form.get("avatar_url", "").strip() or None
            avatar_file = request.files.get("avatar_file")
            if avatar_file and avatar_file.filename:
                avatar_url = save_upload(avatar_file) or avatar_url

            author = Author(name=name, avatar_url=avatar_url)
            user = PortalUser(
                email=email,
                password_hash=generate_password_hash(password),
                role="admin",
                author=author,
            )
            g.db.add_all([author, user])
            g.db.commit()
            flash("Admin account created. You can now log in.", "success")
            return redirect(url_for("login"))

        return render_template("setup_admin.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")

            user = g.db.execute(select(PortalUser).where(PortalUser.email == email)).scalar_one_or_none()
            if not user or not check_password_hash(user.password_hash, password):
                flash("Invalid email or password.", "danger")
                return render_template("login.html")

            if not user.is_active:
                flash("This account is inactive.", "danger")
                return render_template("login.html")

            session["user_id"] = user.id
            flash("Welcome back.", "success")
            return redirect(url_for("dashboard"))

        return render_template("login.html")

    @app.route("/logout")
    def logout():
        session.clear()
        flash("You are logged out.", "info")
        return redirect(url_for("login"))

    @app.route("/profile", methods=["GET", "POST"])
    def profile():
        auth_check = login_required()
        if auth_check:
            return auth_check

        author = g.db.get(Author, g.current_user.author_id)
        if request.method == "POST":
            author.name = request.form.get("name", "").strip() or author.name
            author.bio = request.form.get("bio", "").strip() or None
            
            avatar_url = request.form.get("avatar_url", "").strip() or None
            avatar_file = request.files.get("avatar_file")
            if avatar_file and avatar_file.filename:
                avatar_url = save_upload(avatar_file) or avatar_url
            
            author.avatar_url = avatar_url
            author.website_url = request.form.get("website_url", "").strip() or None
            
            g.db.commit()
            flash("Profile updated successfully.", "success")
            return redirect(url_for("profile"))

        return render_template("profile.html", author=author)

    @app.route("/signup-code", methods=["GET", "POST"])
    def signup_code():
        if request.method == "POST":
            code = request.form.get("code", "").strip()
            invite = validate_invite_or_none(code)
            if invite is None:
                flash("Invalid or expired signup code.", "danger")
                return render_template("signup_code.html")

            session["signup_invite_code"] = invite.code
            return redirect(url_for("signup"))

        return render_template("signup_code.html")

    @app.route("/signup", methods=["GET", "POST"])
    def signup():
        invite_code = session.get("signup_invite_code", "")
        invite = validate_invite_or_none(invite_code)
        if invite is None:
            flash("Enter a valid signup code first.", "warning")
            return redirect(url_for("signup_code"))

        if request.method == "POST":
            name = request.form.get("name", "").strip()
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            bio = request.form.get("bio", "").strip() or None

            if not name or not email or len(password) < 8:
                flash("Provide name, email, and a password with at least 8 chars.", "danger")
                return render_template("signup.html", code=invite.code)

            exists = g.db.execute(select(PortalUser).where(PortalUser.email == email)).scalar_one_or_none()
            if exists:
                flash("Email already used.", "danger")
                return render_template("signup.html", code=invite.code)

            avatar_url = request.form.get("avatar_url", "").strip() or None
            avatar_file = request.files.get("avatar_file")
            if avatar_file and avatar_file.filename:
                avatar_url = save_upload(avatar_file) or avatar_url

            author = Author(name=name, bio=bio, avatar_url=avatar_url)
            user = PortalUser(
                email=email,
                password_hash=generate_password_hash(password),
                role="author",
                author=author,
            )
            invite.used_at = datetime.now(timezone.utc)
            invite.used_by_user_id = user.id
            invite.is_active = False
            g.db.add_all([author, user])
            g.db.flush()
            invite.used_by_user_id = user.id
            g.db.commit()

            session.pop("signup_invite_code", None)
            flash("Account created. Please log in.", "success")
            return redirect(url_for("login"))

        return render_template("signup.html", code=invite.code)

    @app.route("/dashboard")
    def dashboard():
        auth_check = login_required()
        if auth_check:
            return auth_check

        if g.current_user.role == "admin":
            total_articles = g.db.execute(select(func.count(Article.id))).scalar_one()
            total_authors = g.db.execute(select(func.count(Author.id))).scalar_one()
            total_users = g.db.execute(select(func.count(PortalUser.id))).scalar_one()
            my_articles = g.db.execute(
                select(Article)
                .order_by(Article.updated_at.desc().nullslast(), Article.id.desc())
                .limit(6)
            ).scalars().all()
        else:
            total_articles = g.db.execute(
                select(func.count(Article.id)).where(Article.author_id == g.current_user.author_id)
            ).scalar_one()
            total_authors = 1
            total_users = 1
            my_articles = g.db.execute(
                select(Article)
                .where(Article.author_id == g.current_user.author_id)
                .order_by(Article.updated_at.desc().nullslast(), Article.id.desc())
                .limit(6)
            ).scalars().all()

        return render_template(
            "dashboard.html",
            total_articles=total_articles,
            total_authors=total_authors,
            total_users=total_users,
            recent_articles=my_articles,
        )

    @app.route("/articles")
    def article_list():
        auth_check = login_required()
        if auth_check:
            return auth_check

        page = max(request.args.get("page", 1, type=int), 1)
        q = request.args.get("q", "").strip()
        per_page = ARTICLES_PER_PAGE

        stmt = select(Article)
        count_stmt = select(func.count(Article.id))

        if g.current_user.role != "admin":
            stmt = stmt.where(Article.author_id == g.current_user.author_id)
            count_stmt = count_stmt.where(Article.author_id == g.current_user.author_id)

        if q:
            filt = or_(Article.title.ilike(f"%{q}%"), Article.content.ilike(f"%{q}%"))
            stmt = stmt.where(filt)
            count_stmt = count_stmt.where(filt)

        total = g.db.execute(count_stmt).scalar_one()
        pages = max(math.ceil(total / per_page), 1)
        page = min(page, pages)

        articles = g.db.execute(
            stmt.order_by(Article.updated_at.desc().nullslast(), Article.id.desc())
            .offset((page - 1) * per_page)
            .limit(per_page)
        ).scalars().all()

        return render_template("my_articles.html", articles=articles, page=page, pages=pages, q=q)

    @app.route("/editor/new", methods=["GET", "POST"])
    def create_article():
        auth_check = login_required()
        if auth_check:
            return auth_check

        categories = g.db.execute(select(Category).order_by(Category.name.asc())).scalars().all()

        if request.method == "POST":
            title = request.form.get("title", "").strip()
            excerpt = request.form.get("excerpt", "").strip() or None
            content = request.form.get("content", "").strip() or None
            cover_image_url = request.form.get("cover_image_url", "").strip() or None
            
            cover_file = request.files.get("cover_image_file")
            if cover_file and cover_file.filename:
                cover_image_url = save_upload(cover_file) or cover_image_url

            category_id = request.form.get("category_id", type=int)
            raw_tags = request.form.get("tags", "")
            action = request.form.get("action", "save_draft")

            if not title:
                flash("Title is required.", "danger")
                return render_template(
                    "editor.html",
                    article=None,
                    categories=categories,
                    ai_interval_seconds=AI_SUGGESTION_INTERVAL_SECONDS,
                )

            from services.metrics_service import calculate_article_metrics
            s, c, co = calculate_article_metrics(content or "")

            article = Article(
                title=title,
                slug=unique_article_slug(title),
                excerpt=excerpt,
                content=content,
                cover_image_url=cover_image_url,
                category_id=category_id,
                author_id=g.current_user.author_id,
                published_at=datetime.now(timezone.utc) if action == "publish" else None,
                structure_score=s,
                clarity_score=c,
                conciseness_score=co,
            )
            article.tags = parse_tags(raw_tags)

            if g.current_user.role == "admin":
                article.is_featured = request.form.get("is_featured") == "on"

            g.db.add(article)
            g.db.commit()

            flash("Article created successfully.", "success")
            return redirect(url_for("edit_article", article_id=article.id))

        return render_template(
            "editor.html",
            article=None,
            categories=categories,
            ai_interval_seconds=AI_SUGGESTION_INTERVAL_SECONDS,
        )

    @app.route("/editor/<int:article_id>", methods=["GET", "POST"])
    def edit_article(article_id: int):
        auth_check = login_required()
        if auth_check:
            return auth_check

        article = g.db.get(Article, article_id)
        if not article:
            flash("Article not found.", "danger")
            return redirect(url_for("article_list"))
        if not can_edit_article(article):
            flash("You cannot edit this article.", "danger")
            return redirect(url_for("article_list"))

        categories = g.db.execute(select(Category).order_by(Category.name.asc())).scalars().all()

        if request.method == "POST":
            title = request.form.get("title", "").strip()
            excerpt = request.form.get("excerpt", "").strip() or None
            content = request.form.get("content", "").strip() or None
            cover_image_url = request.form.get("cover_image_url", "").strip() or None
            
            cover_file = request.files.get("cover_image_file")
            if cover_file and cover_file.filename:
                cover_image_url = save_upload(cover_file) or cover_image_url

            category_id = request.form.get("category_id", type=int)
            raw_tags = request.form.get("tags", "")
            action = request.form.get("action", "save_draft")

            if not title:
                flash("Title is required.", "danger")
                return render_template(
                    "editor.html",
                    article=article,
                    categories=categories,
                    ai_interval_seconds=AI_SUGGESTION_INTERVAL_SECONDS,
                )

            from services.metrics_service import calculate_article_metrics
            s, c, co = calculate_article_metrics(content or "")

            article.title = title
            article.slug = unique_article_slug(title, article.id)
            article.excerpt = excerpt
            article.content = content
            article.cover_image_url = cover_image_url
            article.category_id = category_id
            article.tags = parse_tags(raw_tags)
            article.published_at = datetime.now(timezone.utc) if action == "publish" else None
            article.structure_score = s
            article.clarity_score = c
            article.conciseness_score = co

            if g.current_user.role == "admin":
                article.is_featured = request.form.get("is_featured") == "on"

            g.db.commit()
            flash("Article updated.", "success")
            return redirect(url_for("edit_article", article_id=article.id))

        return render_template(
            "editor.html",
            article=article,
            categories=categories,
            ai_interval_seconds=AI_SUGGESTION_INTERVAL_SECONDS,
        )

    @app.route("/articles/<int:article_id>/delete", methods=["POST"])
    def delete_article(article_id: int):
        auth_check = login_required()
        if auth_check:
            return auth_check

        article = g.db.get(Article, article_id)
        if not article:
            flash("Article not found.", "danger")
            return redirect(url_for("article_list"))
        if not can_edit_article(article):
            flash("You cannot delete this article.", "danger")
            return redirect(url_for("article_list"))

        g.db.delete(article)
        g.db.commit()
        flash("Article deleted.", "info")
        return redirect(url_for("article_list"))

    @app.route("/admin/invite-codes", methods=["GET", "POST"])
    def admin_invite_codes():
        auth_check = admin_required()
        if auth_check:
            return auth_check

        if request.method == "POST":
            hours_valid = request.form.get("hours_valid", 72, type=int)
            code = generate_unique_invite_code()
            expires_at = datetime.now(timezone.utc) + timedelta(hours=max(hours_valid, 1))

            invite = SignupInviteCode(
                code=code,
                created_by_user_id=g.current_user.id,
                expires_at=expires_at,
                is_active=True,
            )
            g.db.add(invite)
            g.db.commit()
            flash(f"Invite code created: {code}", "success")
            return redirect(url_for("admin_invite_codes"))

        codes = g.db.execute(
            select(SignupInviteCode).order_by(SignupInviteCode.created_at.desc().nullslast(), SignupInviteCode.id.desc())
        ).scalars().all()
        return render_template("admin_codes.html", codes=codes)

    @app.route("/admin/invite-codes/<int:code_id>/revoke", methods=["POST"])
    def revoke_invite_code(code_id: int):
        auth_check = admin_required()
        if auth_check:
            return auth_check

        invite = g.db.get(SignupInviteCode, code_id)
        if invite:
            invite.is_active = False
            g.db.commit()
            flash("Invite code revoked.", "info")

        return redirect(url_for("admin_invite_codes"))

    @app.route("/admin/authors")
    def admin_authors():
        auth_check = admin_required()
        if auth_check:
            return auth_check

        authors = g.db.execute(select(Author).order_by(Author.created_at.desc().nullslast(), Author.id.desc())).scalars().all()
        users = g.db.execute(select(PortalUser)).scalars().all()
        user_map = {u.author_id: u for u in users if u.author_id}
        return render_template("admin_authors.html", authors=authors, user_map=user_map)

    @app.route("/admin/authors/<int:author_id>/delete", methods=["POST"])
    def delete_author(author_id: int):
        auth_check = admin_required()
        if auth_check:
            return auth_check

        author = g.db.get(Author, author_id)
        if not author:
            flash("Author not found.", "danger")
            return redirect(url_for("admin_authors"))

        if g.current_user.author_id == author.id:
            flash("You cannot delete yourself.", "danger")
            return redirect(url_for("admin_authors"))

        linked_users = g.db.execute(select(PortalUser).where(PortalUser.author_id == author.id)).scalars().all()
        for user in linked_users:
            g.db.delete(user)

        g.db.delete(author)
        g.db.commit()
        flash("Author and linked portal user deleted.", "info")
        return redirect(url_for("admin_authors"))

    @app.route("/api/ai/suggestions", methods=["POST"])
    def ai_suggestions():
        auth_check = login_required()
        if auth_check:
            return jsonify({"error": "Unauthorized"}), 401

        payload = request.get_json(silent=True) or {}
        title = payload.get("title", "")
        content = payload.get("content", "")

        from services.metrics_service import calculate_article_metrics
        s, c, co = calculate_article_metrics(content)

        if not content.strip() and not title.strip():
            return jsonify({"suggestions": ["Start writing to get suggestions."], "metrics": {"structure": 0, "clarity": 0, "conciseness": 0}})

        try:
            suggestions = GroqSuggestionService.suggestions(title, content)
            return jsonify({"suggestions": suggestions, "provider": "groq", "metrics": {"structure": s, "clarity": c, "conciseness": co}})
        except GroqServiceError as ex:
            fallback = GroqSuggestionService.local_fallback_suggestions(title, content)
            suggestions = [f"[Validation] {ex.user_message}"] + fallback
            return jsonify({"suggestions": suggestions[:6], "provider": "local-fallback", "metrics": {"structure": s, "clarity": c, "conciseness": co}})
        except Exception:
            fallback = GroqSuggestionService.local_fallback_suggestions(title, content)
            suggestions = ["[Validation] AI had an unexpected issue. Showing local guidance."] + fallback
            return jsonify({"suggestions": suggestions[:6], "provider": "local-fallback", "metrics": {"structure": s, "clarity": c, "conciseness": co}})

    # Add new columns to articles table if they don't exist
    with engine.begin() as conn:
        try:
            conn.execute(text("ALTER TABLE articles ADD COLUMN IF NOT EXISTS structure_score INTEGER DEFAULT 0 NOT NULL;"))
            conn.execute(text("ALTER TABLE articles ADD COLUMN IF NOT EXISTS clarity_score INTEGER DEFAULT 0 NOT NULL;"))
            conn.execute(text("ALTER TABLE articles ADD COLUMN IF NOT EXISTS conciseness_score INTEGER DEFAULT 0 NOT NULL;"))
        except Exception:
            pass # In case SQLite or dialect that does not support IF NOT EXISTS

    # Ensure portal tables exist without modifying existing blog tables.
    Base.metadata.create_all(bind=engine, tables=[PortalUser.__table__, SignupInviteCode.__table__])

    return app

app = create_app()

if __name__ == "__main__":
    app.run()

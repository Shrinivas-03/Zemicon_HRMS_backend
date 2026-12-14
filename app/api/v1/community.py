from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from app.api.dependencies import Principal, get_principal
from app.db.session import get_db
from app.models import (
    AuditLog,
    CommunityPost,
    CommunityPostReaction,
    CommunityReply,
    Profile,
    UserAccount,
)
from app.schemas.community import (
    CommunityCategory,
    CommunityPinUpdate,
    CommunityPostCreate,
    CommunityPostType,
    CommunityReplyCreate,
    CommunitySolutionUpdate,
)
from app.services.notification_policy import notify_once


router = APIRouter(prefix='/community', tags=['community'])

CATEGORIES = [
    {'id': 'general', 'label': 'General', 'description': 'Everyday conversations across the workspace.'},
    {'id': 'questions', 'label': 'Questions & help', 'description': 'Ask for help and share what worked.'},
    {'id': 'announcements', 'label': 'Announcements', 'description': 'Updates from workspace leads.'},
    {'id': 'ideas', 'label': 'Ideas & feedback', 'description': 'Suggest improvements and discuss new ideas.'},
    {'id': 'culture', 'label': 'People & culture', 'description': 'Connect across teams and share experiences.'},
    {'id': 'recognition', 'label': 'Team wins', 'description': 'Celebrate milestones and great work.'},
]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    normalized = value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
    return normalized.isoformat()


def _person_json(profile: Profile | None) -> dict:
    if profile is None:
        return {'id': None, 'name': 'Former workspace member', 'department': None}
    return {'id': str(profile.id), 'name': profile.name, 'department': profile.department}


def _is_moderator(user: Principal) -> bool:
    return bool({'Admin', 'Lead'} & user.roles)


def _post_json(
    post: CommunityPost,
    author: Profile | None,
    reply_count: int,
    likes_count: int,
    current_user_liked: bool,
    *,
    body_preview: bool = False,
) -> dict:
    return {
        'id': str(post.id),
        'title': post.title,
        'body': post.body[:800] if body_preview else post.body,
        'category': post.category,
        'post_type': post.post_type,
        'tags': post.tags or [],
        'is_pinned': post.is_pinned,
        'author': _person_json(author),
        'reply_count': reply_count,
        'likes_count': likes_count,
        'current_user_liked': current_user_liked,
        'solution_reply_id': str(post.solution_reply_id) if post.solution_reply_id else None,
        'created_at': _iso(post.created_at),
        'updated_at': _iso(post.updated_at),
        'last_activity_at': _iso(post.last_activity_at),
    }


def _get_post(db: Session, post_id: UUID, *, lock: bool = False) -> CommunityPost:
    query = select(CommunityPost).where(CommunityPost.id == post_id)
    if lock:
        query = query.with_for_update()
    post = db.scalar(query)
    if post is None:
        raise HTTPException(404, 'Community post not found')
    return post


@router.get('/summary')
def community_summary(user: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    del user  # Authentication is required for all community data.
    week_ago = _now() - timedelta(days=7)
    category_counts = dict(db.execute(
        select(CommunityPost.category, func.count(CommunityPost.id))
        .group_by(CommunityPost.category)
    ).all())
    no_replies = ~exists(select(CommunityReply.id).where(CommunityReply.post_id == CommunityPost.id))
    return {
        'total_posts': db.scalar(select(func.count(CommunityPost.id))) or 0,
        'unanswered_questions': db.scalar(select(func.count(CommunityPost.id)).where(
            CommunityPost.post_type == 'question', no_replies,
        )) or 0,
        'posts_this_week': db.scalar(select(func.count(CommunityPost.id)).where(
            CommunityPost.created_at >= week_ago,
        )) or 0,
        'categories': [
            {**category, 'post_count': int(category_counts.get(category['id'], 0))}
            for category in CATEGORIES
        ],
    }


@router.get('/posts')
def list_community_posts(
    category: CommunityCategory | None = None,
    post_type: CommunityPostType | None = None,
    sort: Literal['latest', 'active', 'unanswered', 'popular'] = 'latest',
    q: str | None = Query(default=None, max_length=120),
    limit: int = Query(default=20, ge=1, le=50),
    offset: int = Query(default=0, ge=0),
    user: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    filters = []
    if category:
        filters.append(CommunityPost.category == category)
    if post_type:
        filters.append(CommunityPost.post_type == post_type)
    if q and q.strip():
        term = f'%{q.strip()}%'
        filters.append(CommunityPost.title.ilike(term) | CommunityPost.body.ilike(term))

    reply_exists = exists(select(CommunityReply.id).where(CommunityReply.post_id == CommunityPost.id))
    if sort == 'unanswered':
        filters.extend((CommunityPost.post_type == 'question', ~reply_exists))

    total = db.scalar(select(func.count(CommunityPost.id)).where(*filters)) or 0
    reply_count = select(func.count(CommunityReply.id)).where(
        CommunityReply.post_id == CommunityPost.id,
    ).scalar_subquery()
    likes_count = select(func.count(CommunityPostReaction.id)).where(
        CommunityPostReaction.post_id == CommunityPost.id,
    ).scalar_subquery()
    liked = exists(select(CommunityPostReaction.id).where(
        CommunityPostReaction.post_id == CommunityPost.id,
        CommunityPostReaction.user_id == user.id,
    ))
    statement = (
        select(CommunityPost, Profile, reply_count, likes_count, liked)
        .outerjoin(Profile, Profile.id == CommunityPost.author_id)
        .where(*filters)
    )
    if sort == 'active':
        order = (CommunityPost.last_activity_at.desc(), CommunityPost.created_at.desc())
    elif sort == 'popular':
        order = (likes_count.desc(), CommunityPost.last_activity_at.desc())
    else:
        order = (CommunityPost.created_at.desc(),)
    rows = db.execute(
        statement.order_by(CommunityPost.is_pinned.desc(), *order, CommunityPost.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()
    return {
        'items': [
            _post_json(post, author, int(replies), int(likes), bool(is_liked), body_preview=True)
            for post, author, replies, likes, is_liked in rows
        ],
        'total': int(total),
        'limit': limit,
        'offset': offset,
    }


@router.post('/posts', status_code=201)
def create_community_post(
    data: CommunityPostCreate,
    user: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    if data.post_type == 'announcement' and not _is_moderator(user):
        raise HTTPException(403, 'Only workspace leads and admins can publish announcements')

    now = _now()
    post = CommunityPost(
        id=uuid4(), author_id=user.id, title=data.title, body=data.body,
        category=data.category, post_type=data.post_type, tags=data.tags,
        created_at=now, updated_at=now, last_activity_at=now,
    )
    db.add(post)
    db.flush()

    if data.post_type == 'announcement':
        recipients = db.scalars(select(Profile.id).join(
            UserAccount, UserAccount.id == Profile.id,
        ).where(
            Profile.is_active.is_(True), UserAccount.is_active.is_(True), Profile.id != user.id,
        )).all()
        for recipient_id in recipients:
            notify_once(
                db,
                key=str(post.id),
                user_id=recipient_id,
                event_type='community_announcement',
                title='New community announcement',
                message=post.title,
                link_url=f'/community/{post.id}',
            )

    db.commit()
    db.refresh(post)
    return _post_json(post, db.get(Profile, user.id), 0, 0, False)


@router.get('/posts/{post_id}')
def get_community_post(
    post_id: UUID,
    reply_limit: int = Query(default=50, ge=1, le=100),
    reply_offset: int = Query(default=0, ge=0),
    user: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    post = _get_post(db, post_id)
    author = db.get(Profile, post.author_id) if post.author_id else None
    reply_count = db.scalar(select(func.count(CommunityReply.id)).where(
        CommunityReply.post_id == post.id,
    )) or 0
    likes_count = db.scalar(select(func.count(CommunityPostReaction.id)).where(
        CommunityPostReaction.post_id == post.id,
    )) or 0
    current_user_liked = db.scalar(select(CommunityPostReaction.id).where(
        CommunityPostReaction.post_id == post.id,
        CommunityPostReaction.user_id == user.id,
    )) is not None
    reply_rows = db.execute(
        select(CommunityReply, Profile)
        .outerjoin(Profile, Profile.id == CommunityReply.author_id)
        .where(CommunityReply.post_id == post.id)
        .order_by(CommunityReply.created_at.asc(), CommunityReply.id.asc())
        .offset(reply_offset)
        .limit(reply_limit)
    ).all()
    return {
        **_post_json(post, author, int(reply_count), int(likes_count), current_user_liked),
        'replies': [
            {
                'id': str(reply.id),
                'post_id': str(reply.post_id),
                'body': reply.body,
                'author': _person_json(reply_author),
                'created_at': _iso(reply.created_at),
                'is_solution': reply.id == post.solution_reply_id,
            }
            for reply, reply_author in reply_rows
        ],
        'reply_total': int(reply_count),
        'reply_limit': reply_limit,
        'reply_offset': reply_offset,
    }


@router.post('/posts/{post_id}/replies', status_code=201)
def create_community_reply(
    post_id: UUID,
    data: CommunityReplyCreate,
    user: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    post = _get_post(db, post_id, lock=True)
    now = _now()
    reply = CommunityReply(
        id=uuid4(), post_id=post.id, author_id=user.id, body=data.body,
        created_at=now,
    )
    post.last_activity_at = now
    post.updated_at = now
    db.add(reply)
    db.flush()

    if post.author_id and post.author_id != user.id:
        notify_once(
            db,
            key=str(reply.id),
            user_id=post.author_id,
            event_type='community_reply',
            title=f'{user.name or "A coworker"} replied to your post',
            message=post.title,
            link_url=f'/community/{post.id}',
        )

    db.commit()
    return {
        'id': str(reply.id),
        'post_id': str(reply.post_id),
        'body': reply.body,
        'author': _person_json(db.get(Profile, user.id)),
        'created_at': _iso(reply.created_at),
        'is_solution': False,
    }


@router.post('/posts/{post_id}/like')
def toggle_community_post_like(
    post_id: UUID,
    user: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    post = _get_post(db, post_id, lock=True)
    reaction = db.scalar(select(CommunityPostReaction).where(
        CommunityPostReaction.post_id == post.id,
        CommunityPostReaction.user_id == user.id,
    ))
    if reaction:
        db.delete(reaction)
        current_user_liked = False
    else:
        db.add(CommunityPostReaction(post_id=post.id, user_id=user.id))
        current_user_liked = True
    db.flush()
    likes_count = db.scalar(select(func.count(CommunityPostReaction.id)).where(
        CommunityPostReaction.post_id == post.id,
    )) or 0
    db.commit()
    return {'current_user_liked': current_user_liked, 'likes_count': int(likes_count)}


@router.patch('/posts/{post_id}/pin')
def set_community_post_pin(
    post_id: UUID,
    data: CommunityPinUpdate,
    user: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    if not _is_moderator(user):
        raise HTTPException(403, 'Only workspace leads and admins can pin community posts')
    post = _get_post(db, post_id, lock=True)
    post.is_pinned = data.is_pinned
    db.add(AuditLog(
        actor_id=user.id,
        action='community_post_pinned' if data.is_pinned else 'community_post_unpinned',
        record_type='community_post',
        record_id=str(post.id),
        details={'title': post.title},
    ))
    db.commit()
    return {'id': str(post.id), 'is_pinned': post.is_pinned}


@router.patch('/posts/{post_id}/solution')
def set_community_solution(
    post_id: UUID,
    data: CommunitySolutionUpdate,
    user: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    post = _get_post(db, post_id, lock=True)
    if post.post_type != 'question':
        raise HTTPException(400, 'Only questions can have an accepted answer')
    if post.author_id != user.id and not _is_moderator(user):
        raise HTTPException(403, 'Only the question author or a workspace lead can accept an answer')

    if data.reply_id is None:
        post.solution_reply_id = None
    else:
        reply = db.scalar(select(CommunityReply).where(
            CommunityReply.id == data.reply_id,
            CommunityReply.post_id == post.id,
        ))
        if reply is None:
            raise HTTPException(404, 'Reply not found in this discussion')
        post.solution_reply_id = reply.id
        if reply.author_id and reply.author_id != user.id:
            notify_once(
                db,
                key=f'solution:{post.id}:{reply.id}',
                user_id=reply.author_id,
                event_type='community_solution',
                title='Your answer was accepted',
                message=post.title,
                link_url=f'/community/{post.id}',
            )
    db.commit()
    return {'id': str(post.id), 'solution_reply_id': str(post.solution_reply_id) if post.solution_reply_id else None}

"""Sign-in, sessions, password resets, invitations and sign-up (/api/v1/auth/...), and the signed-in person's company
and its team. The Microsoft callback is in config/urls.py: its address is registered with Microsoft, so it is not
versioned."""

from django.urls import path

from apps.accounts.views import auth, company, team

urlpatterns = [
    path("auth/me", auth.me),
    path("auth/login", auth.login),
    path("auth/refresh", auth.refresh),
    path("auth/logout", auth.logout),
    path("auth/password", auth.change_password),
    path("auth/account/delete", auth.delete_account),
    path("auth/password-reset/request", auth.password_reset_request),
    path("auth/password-reset", auth.password_reset),
    path("auth/password-reset/check", auth.password_reset_check),
    path("auth/sessions", auth.session_list),
    path("auth/sessions/sign-out-others", auth.sessions_sign_out_others),
    path("auth/sessions/<str:session_id>", auth.session_detail),
    path("auth/invitation", auth.invitation),
    path("auth/invitations/<int:invitation_id>/accept", auth.invitation_accept),
    path("auth/signup", auth.signup),
    path("auth/register", auth.register),
    path("auth/register/confirm", auth.register_confirm),
    path("auth/microsoft", auth.microsoft_login),
    path("company", company.my_company),
    path("company/delete", company.delete_company),
    path("company/setup", company.company_setup),
    path("team", team.members),
    path("team/<int:user_id>", team.member_detail),
    path("team/<int:user_id>/transfer-ownership", team.transfer_ownership),
    path("team/invitations/<int:invitation_id>", team.invitation_detail),
    path("team/invitations/<int:invitation_id>/renew", team.invitation_renew),
]

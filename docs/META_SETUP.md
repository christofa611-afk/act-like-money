# Meta Page token: one-time setup (free, about 10 minutes)

This token lets the pipeline do what Buffer can't: publish Reels with Meta's AI label, label the card posts AI-made, and post the affiliate first comment.

1. Go to https://developers.facebook.com/apps and choose **Create app**. Pick the "Other" use case, then app type **Business**. You are the app admin, so it works on your own Page without App Review.
2. Open **Tools > Graph API Explorer**. Select your app, choose **Get Page Access Token**, and tick these permissions: `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`, `pages_manage_engagement`. Approve the Act Like Money Page.
3. Make it long-lived. Open **Tools > Access Token Debugger**, paste the token, and press **Extend Access Token**. A Page token taken from an extended user token does not expire.
4. On GitHub, open the repo's Settings, then Secrets and variables, then Actions. Add a new secret named `META_PAGE_TOKEN` and paste the token. The Page ID is already set (1548319211688701). If you ever switch Pages, add a variable named `META_PAGE_ID`.

Never paste the token in chat.

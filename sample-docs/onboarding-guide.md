# Northwind Cloud — Onboarding Guide

_A step-by-step guide to getting your team up and running on Northwind Cloud_

Welcome to Northwind Cloud. This guide walks a new account administrator through
the first days of setup: inviting your team, connecting your tools, building your
first automated workflow, and confirming everything is working. Following these
steps in order gives your team the fastest path to value.

## Before You Begin

You will complete onboarding most smoothly if you have the following ready:

- Administrator access to the Northwind Cloud account (the person who created the
  account is the first administrator).
- A list of the teammates you want to invite, along with their work email
  addresses.
- Login credentials or API keys for any tools you plan to connect, such as your
  team's chat, ticketing, or storage systems.

Onboarding typically takes 30 to 60 minutes for a small team.

## Step 1: Invite Your Team

Getting your teammates into the workspace is the foundation for everything else, so
it comes first.

**The first step to invite a team member is to open Settings → Team → Invite
Member and enter the person's work email address.** After entering the email, choose
a role for the invitee (see roles below), then send the invitation. The invitee
receives an email with a secure link to accept the invitation and set their
password. Pending invitations appear in the Team list and can be resent or revoked
at any time.

You can invite several people at once by entering multiple email addresses
separated by commas. Each invited user counts as a seat against your plan once they
accept, so keep your seat count in mind as you invite.

### Team Roles

Northwind Cloud uses role-based access control. The available roles are:

- **Administrator.** Full access, including billing, team management, and security
  settings.
- **Editor.** Can create, edit, and run workflows, but cannot manage billing or
  team membership.
- **Viewer.** Can view workflows and run history but cannot make changes.

Assign the least-privileged role that lets each teammate do their job. You can
change a member's role later from the Team settings.

## Step 2: Set Up Your Workspace Profile

Once your team is invited, personalize the workspace. From Settings → Workspace, set
your organization name, time zone, and default notification preferences. The time
zone you choose is used when scheduling automated workflows and when displaying run
history, so it is worth setting correctly at the start.

## Step 3: Connect Your First Integration

Northwind Cloud is most useful when connected to the tools your team already uses.
Go to Settings → Integrations and choose a tool to connect. You will be guided
through an authorization flow, usually by signing in to the third-party tool and
approving access. Connected integrations become available as triggers and actions
when you build workflows. The product overview lists the integrations supported out
of the box; you can start with whichever your team relies on most.

## Step 4: Build Your First Workflow

With an integration connected, build a simple workflow to see the platform in
action.

1. Go to **Workflows → New Workflow**.
2. Choose a **trigger** — the event that starts the workflow, such as a new ticket
   being created in your connected ticketing tool.
3. Add one or more **actions** — the steps that run when the trigger fires, such as
   posting a message to a chat channel or updating a record.
4. Use the **Test** button to run the workflow once with sample data and confirm the
   result looks right.
5. When you are satisfied, toggle the workflow to **Active**.

Start with something small and reliable. You can always add steps, branches, and
conditions later.

## Step 5: Review Run History

After your workflow has been active for a while, open **Workflows → Run History** to
see each run, whether it succeeded, and the data it processed. Run history is your
main tool for confirming automations behave as expected and for troubleshooting when
they do not. Failed runs include an error message and can be retried.

## Step 6: Set Notification Preferences

Decide how your team wants to hear about important events. From Settings →
Notifications, you can choose to be alerted when a workflow fails, when usage
approaches a plan limit, or when an integration disconnects. Routing failure alerts
to a shared channel helps your team respond quickly.

## Onboarding Checklist

Use this checklist to confirm you have completed the essentials:

- [ ] Invited your team and assigned appropriate roles.
- [ ] Set the workspace name and time zone.
- [ ] Connected at least one integration.
- [ ] Built and activated your first workflow.
- [ ] Reviewed run history to confirm a successful run.
- [ ] Configured failure notifications.

## Getting Help

If you get stuck during onboarding, help is available. In-app documentation is
linked from every settings page, and you can open a support request from the Help
menu. For urgent issues, follow the procedures in the support escalation guide.
Your account may also include a dedicated onboarding contact depending on your plan.
Welcome aboard, and enjoy automating your work with Northwind Cloud.

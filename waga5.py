import discord
from discord.ext import commands
from discord import app_commands
import json
import asyncio
import time
from pathlib import Path

# files and tokens
with open("config.json", "r") as f:
    config = json.load(f)

TOKEN = config["token"]
REQUEST_CHANNEL_ID = config["request_channel_id"]
ADMIN_ROLE_ID = config["admin_role_id"]
GROUP_LINK = config.get("group_link", "https://www.roblox.com/groups/YOUR_GROUP_ID")

BALANCE_FILE = Path(config.get("balance_file", "balances.json"))
DEPOSIT_LOG = Path(config.get("deposit_log", "deposit.txt"))
WITHDRAW_LOG = Path(config.get("withdraw_log", "withdraw.txt"))
TRANSFER_LOG = Path(config.get("transfer_log", "transfer.txt"))

BALANCE_FILE.touch(exist_ok=True)
DEPOSIT_LOG.touch(exist_ok=True)
WITHDRAW_LOG.touch(exist_ok=True)
TRANSFER_LOG.touch(exist_ok=True)

balance_lock = asyncio.Lock()
active_operations = set()

def load_balances():
    content = BALANCE_FILE.read_text().strip()
    return {} if content == "" else json.loads(content)

def save_balances(data):
    BALANCE_FILE.write_text(json.dumps(data, indent=2))

async def get_balance(uid: int) -> int:
    async with balance_lock:
        return load_balances().get(str(uid), 0)

async def add_balance(uid: int, amt: int):
    async with balance_lock:
        data = load_balances()
        data[str(uid)] = data.get(str(uid), 0) + amt
        save_balances(data)

async def remove_balance(uid: int, amt: int) -> bool:
    async with balance_lock:
        data = load_balances()
        current = data.get(str(uid), 0)
        if current < amt:
            return False
        data[str(uid)] = current - amt
        save_balances(data)
        return True

intents = discord.Intents.default()
intents.members = True
intents.message_content = True
bot = commands.Bot(command_prefix="!", intents=intents)

def make_embed(title, desc, color=discord.Color.blurple()):
    return discord.Embed(title=title, description=desc, color=color)

def is_admin(member: discord.Member):
    return any(r.id == ADMIN_ROLE_ID for r in member.roles)

class AccountView(discord.ui.View):
    def __init__(self, owner_id):
        super().__init__(timeout=300)
        self.owner_id = owner_id

    async def interaction_check(self, interaction):
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message(
                embed=make_embed("Access Denied", "This is not your panel.", discord.Color.red()),
                ephemeral=True
            )
            return False
        return True

    @discord.ui.button(label="Deposit", style=discord.ButtonStyle.green)
    async def deposit(self, interaction, _):
        if interaction.user.id in active_operations:
            await interaction.response.send_message(
                embed=make_embed("Operation In Progress", "Complete your current operation first.", discord.Color.red()),
                ephemeral=True
            )
            return
        await interaction.response.send_modal(DepositModal(interaction.user))

    @discord.ui.button(label="Withdraw", style=discord.ButtonStyle.red)
    async def withdraw(self, interaction, _):
        if interaction.user.id in active_operations:
            await interaction.response.send_message(
                embed=make_embed("Operation In Progress", "Complete your current operation first.", discord.Color.red()),
                ephemeral=True
            )
            return
        bal = await get_balance(interaction.user.id)
        if bal <= 0:
            await interaction.response.send_message(
                embed=make_embed("Insufficient Balance", "You have no RBX to withdraw.", discord.Color.red()),
                ephemeral=True
            )
            return
        await interaction.response.send_modal(WithdrawModal(interaction.user))

    @discord.ui.button(label="Transfer", style=discord.ButtonStyle.blurple)
    async def transfer(self, interaction, _):
        if interaction.user.id in active_operations:
            await interaction.response.send_message(
                embed=make_embed("Operation In Progress", "Complete your current operation first.", discord.Color.red()),
                ephemeral=True
            )
            return
        bal = await get_balance(interaction.user.id)
        if bal <= 0:
            await interaction.response.send_message(
                embed=make_embed("Insufficient Balance", "You have no RBX to transfer.", discord.Color.red()),
                ephemeral=True
            )
            return
        
        active_operations.add(interaction.user.id)
        embed = make_embed(
            "Transfer RBX",
            "Type: `@user amount`\nExample: `@John 100`\n\nYou have 5 minutes."
        )
        await interaction.response.send_message(embed=embed, ephemeral=False)
        
        def check(m):
            return m.author.id == interaction.user.id and m.channel == interaction.channel
        
        try:
            msg = await bot.wait_for('message', check=check, timeout=300)
            parts = msg.content.strip().split()
            
            if len(parts) != 2:
                await interaction.followup.send(
                    embed=make_embed("Invalid Format", "Use: `@user amount`", discord.Color.red()),
                    ephemeral=False
                )
                active_operations.discard(interaction.user.id)
                return
            
            mention = parts[0]
            if not mention.startswith('<@') or not mention.endswith('>'):
                await interaction.followup.send(
                    embed=make_embed("Invalid Format", "You must mention a user. Example: `@John 100`", discord.Color.red()),
                    ephemeral=False
                )
                active_operations.discard(interaction.user.id)
                return
            
            recipient_id = int(mention.strip('<@!>'))
            
            try:
                amount = int(parts[1])
            except ValueError:
                await interaction.followup.send(
                    embed=make_embed("Invalid Input", "Amount must be a number.", discord.Color.red()),
                    ephemeral=False
                )
                active_operations.discard(interaction.user.id)
                return
            
            if amount <= 0:
                await interaction.followup.send(
                    embed=make_embed("Invalid Amount", "Amount must be > 0.", discord.Color.red()),
                    ephemeral=False
                )
                active_operations.discard(interaction.user.id)
                return
            
            if recipient_id == interaction.user.id:
                await interaction.followup.send(
                    embed=make_embed("Invalid Transfer", "Cannot transfer to yourself.", discord.Color.red()),
                    ephemeral=False
                )
                active_operations.discard(interaction.user.id)
                return
            
            bal = await get_balance(interaction.user.id)
            if bal < amount:
                await interaction.followup.send(
                    embed=make_embed("Insufficient Balance", f"You only have {bal} RBX.", discord.Color.red()),
                    ephemeral=False
                )
                active_operations.discard(interaction.user.id)
                return
            
            try:
                recipient = await interaction.guild.fetch_member(recipient_id)
            except:
                await interaction.followup.send(
                    embed=make_embed("User Not Found", "User not in this server.", discord.Color.red()),
                    ephemeral=False
                )
                active_operations.discard(interaction.user.id)
                return
            
            embed = make_embed(
                "Confirm Transfer",
                f"Transfer **{amount} RBX** to {recipient.mention}?\n\nCannot be undone."
            )
            await interaction.followup.send(embed=embed, view=TransferConfirmView(interaction.user, recipient, amount), ephemeral=False)
            
        except asyncio.TimeoutError:
            await interaction.followup.send(
                embed=make_embed("Transfer Expired", "Took too long. Cancelled.", discord.Color.orange()),
                ephemeral=False
            )
            active_operations.discard(interaction.user.id)

# deposit mechanics
class DepositModal(discord.ui.Modal, title="Deposit RBX"):
    amount = discord.ui.TextInput(label="Amount", placeholder="Enter amount > 0", required=True)
    roblox = discord.ui.TextInput(label="Roblox Username", required=True)

    def __init__(self, user):
        super().__init__()
        self.user = user

    async def on_submit(self, interaction):
        try:
            amt = int(self.amount.value)
            if amt <= 0:
                await interaction.response.send_message(
                    embed=make_embed("Invalid Amount", "Amount must be > 0.", discord.Color.red()),
                    ephemeral=True
                )
                return
        except ValueError:
            await interaction.response.send_message(
                embed=make_embed("Invalid Input", "Enter a valid number.", discord.Color.red()),
                ephemeral=True
            )
            return

        try:
            active_operations.add(self.user.id)
            ch = await interaction.guild.create_text_channel(
                f"deposit-{self.user.name}",
                overwrites={
                    interaction.guild.default_role: discord.PermissionOverwrite(view_channel=False),
                    self.user: discord.PermissionOverwrite(view_channel=True),
                    interaction.guild.get_role(ADMIN_ROLE_ID): discord.PermissionOverwrite(view_channel=True)
                }
            )

            req_channel = interaction.guild.get_channel(REQUEST_CHANNEL_ID)
            embed = make_embed(
                "Deposit Request",
                f"User: {self.user.mention}\nAmount: **{amt} RBX**\nRoblox: `{self.roblox.value}`\nTicket: {ch.mention}"
            )
            await req_channel.send(embed=embed, view=DepositAdminView(self.user, amt, ch.id, self.roblox.value))
            await interaction.response.send_message(embed=make_embed("Created", f"Ticket: {ch.mention}"), ephemeral=True)
        except Exception as e:
            active_operations.discard(self.user.id)
            await interaction.response.send_message(
                embed=make_embed("Error", f"Failed: {str(e)}", discord.Color.red()),
                ephemeral=True
            )

class DepositAdminView(discord.ui.View):
    def __init__(self, user, amount, channel_id, roblox_username):
        super().__init__(timeout=None)
        self.user = user
        self.amount = amount
        self.channel_id = channel_id
        self.roblox_username = roblox_username
        self.used = False

    async def interaction_check(self, interaction):
        if not is_admin(interaction.user):
            await interaction.response.send_message(
                embed=make_embed("Access Denied", "Admin only.", discord.Color.red()),
                ephemeral=True
            )
            return False
        return True

    @discord.ui.button(label="Accept", style=discord.ButtonStyle.green)
    async def accept(self, interaction, _):
        if self.used:
            await interaction.response.send_message(
                embed=make_embed("Already Processed", "Already handled.", discord.Color.red()),
                ephemeral=True
            )
            return
        self.used = True
        await interaction.response.send_modal(GamepassModal(self.user, self.amount, self.channel_id))

    @discord.ui.button(label="Decline", style=discord.ButtonStyle.red)
    async def decline(self, interaction, _):
        if self.used:
            await interaction.response.send_message(
                embed=make_embed("Already Processed", "Already handled.", discord.Color.red()),
                ephemeral=True
            )
            return
        self.used = True
        
        ch = interaction.guild.get_channel(self.channel_id)
        if ch:
            embed = make_embed("Payment Failed", "Payment not received. Try again.")
            await ch.send(embed=embed, view=DepositRetryView(self.user, self.amount, self.channel_id))
        
        await interaction.response.send_message(embed=make_embed("Sent", "User can retry or cancel."), ephemeral=True)

class DepositRetryView(discord.ui.View):
    def __init__(self, user, amount, channel_id):
        super().__init__(timeout=None)
        self.user = user
        self.amount = amount
        self.channel_id = channel_id
        self.used = False

    async def interaction_check(self, interaction):
        if interaction.user != self.user:
            await interaction.response.send_message(
                embed=make_embed("Access Denied", "Only requester.", discord.Color.red()),
                ephemeral=True
            )
            return False
        return True

    @discord.ui.button(label="✅ I have paid", style=discord.ButtonStyle.green)
    async def retry(self, interaction, _):
        if self.used:
            await interaction.response.send_message(
                embed=make_embed("Already Submitted", "Already submitted.", discord.Color.orange()),
                ephemeral=True
            )
            return
        self.used = True
        
        try:
            req = interaction.guild.get_channel(REQUEST_CHANNEL_ID)
            await req.send(
                embed=make_embed("Deposit Confirmation", f"{self.user.mention} claims payment for **{self.amount} RBX**."),
                view=AdminConfirmDeposit(self.user, self.amount, self.channel_id)
            )
            await interaction.response.send_message(embed=make_embed("Sent", "Waiting for admin."), ephemeral=True)
        except Exception as e:
            self.used = False
            await interaction.response.send_message(
                embed=make_embed("Error", f"Failed: {str(e)}", discord.Color.red()),
                ephemeral=True
            )

    @discord.ui.button(label="❌ Cancel", style=discord.ButtonStyle.red)
    async def cancel(self, interaction, _):
        if self.used:
            return
        self.used = True
        
        active_operations.discard(self.user.id)
        
        ch = interaction.guild.get_channel(self.channel_id)
        if ch:
            await ch.delete()
        
        await interaction.response.send_message(
            embed=make_embed("Deposit Cancelled", "Deposit request cancelled.", discord.Color.orange()),
            ephemeral=True
        )

class GamepassModal(discord.ui.Modal, title="Gamepass Link"):
    link = discord.ui.TextInput(label="Gamepass URL", required=True)

    def __init__(self, user, amount, channel_id):
        super().__init__()
        self.user = user
        self.amount = amount
        self.channel_id = channel_id

    async def on_submit(self, interaction):
        try:
            ch = interaction.guild.get_channel(self.channel_id)
            await ch.send(
                embed=make_embed("Payment Required", f"Purchase: {self.link.value}"),
                view=DepositConfirmView(self.user, self.amount, self.channel_id)
            )
            await interaction.response.send_message(embed=make_embed("Sent", "Waiting for payment."), ephemeral=True)
        except Exception as e:
            await interaction.response.send_message(
                embed=make_embed("Error", f"Failed: {str(e)}", discord.Color.red()),
                ephemeral=True
            )

class DepositConfirmView(discord.ui.View):
    def __init__(self, user, amount, channel_id):
        super().__init__(timeout=None)
        self.user = user
        self.amount = amount
        self.channel_id = channel_id
        self.done = False

    async def interaction_check(self, interaction):
        if interaction.user != self.user:
            await interaction.response.send_message(
                embed=make_embed("Access Denied", "Only requester.", discord.Color.red()),
                ephemeral=True
            )
            return False
        return True

    @discord.ui.button(label="I Have Paid", style=discord.ButtonStyle.green)
    async def paid(self, interaction, _):
        if self.done:
            await interaction.response.send_message(
                embed=make_embed("Already Submitted", "Already submitted.", discord.Color.orange()),
                ephemeral=True
            )
            return
        self.done = True
        try:
            req = interaction.guild.get_channel(REQUEST_CHANNEL_ID)
            await req.send(
                embed=make_embed("Deposit Confirmation", f"{self.user.mention} claims payment for **{self.amount} RBX**."),
                view=AdminConfirmDeposit(self.user, self.amount, self.channel_id)
            )
            await interaction.response.send_message(embed=make_embed("Sent", "Waiting for admin."), ephemeral=True)
        except Exception as e:
            self.done = False
            await interaction.response.send_message(
                embed=make_embed("Error", f"Failed: {str(e)}", discord.Color.red()),
                ephemeral=True
            )
class AdminConfirmDeposit(discord.ui.View):
    def __init__(self, user, amount, channel_id):
        super().__init__(timeout=None)
        self.user = user
        self.amount = amount
        self.channel_id = channel_id
        self.used = False

    async def interaction_check(self, interaction):
        if not is_admin(interaction.user):
            await interaction.response.send_message(
                embed=make_embed("Access Denied", "Admin only.", discord.Color.red()),
                ephemeral=True
            )
            return False
        return True

    @discord.ui.button(label="Confirm", style=discord.ButtonStyle.green)
    async def confirm(self, interaction, _):
        if self.used:
            await interaction.response.send_message(
                embed=make_embed("Already Processed", "Already handled.", discord.Color.red()),
                ephemeral=True
            )
            return
        self.used = True
        
        try:
            await add_balance(self.user.id, self.amount)
            with open(DEPOSIT_LOG, "a") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} - {self.user} (ID: {self.user.id}) deposited {self.amount} RBX\n")
            
            active_operations.discard(self.user.id)
            
            try:
                await self.user.send(embed=make_embed("Deposit Successful", f"+{self.amount} RBX!", discord.Color.green()))
            except discord.Forbidden:
                pass
            
            await interaction.response.send_message(embed=make_embed("Done", f"Added {self.amount} RBX to {self.user.mention}."), ephemeral=True)
            
            ch = interaction.guild.get_channel(self.channel_id)
            if ch:
                await ch.delete()
        except Exception as e:
            self.used = False
            await interaction.response.send_message(
                embed=make_embed("Error", f"Failed: {str(e)}", discord.Color.red()),
                ephemeral=True
            )

    @discord.ui.button(label="Reject", style=discord.ButtonStyle.red)
    async def reject(self, interaction, _):
        if self.used:
            await interaction.response.send_message(
                embed=make_embed("Already Processed", "Already handled.", discord.Color.red()),
                ephemeral=True
            )
            return
        self.used = True
        
        ch = interaction.guild.get_channel(self.channel_id)
        if ch:
            embed = make_embed("Payment Failed", "Payment not received. Try again.")
            await ch.send(embed=embed, view=DepositRetryView(self.user, self.amount, self.channel_id))
        
        await interaction.response.send_message(
            embed=make_embed("Rejected", f"Rejected {self.user.mention}."),
            ephemeral=False
        )

# Withdrawal mechanics

class WithdrawModal(discord.ui.Modal, title="Withdraw RBX"):
    amount = discord.ui.TextInput(label="Amount", placeholder="Enter amount > 0", required=True)
    roblox = discord.ui.TextInput(label="Roblox Username", required=True)

    def __init__(self, user):
        super().__init__()
        self.user = user

    async def on_submit(self, interaction):
        try:
            amt = int(self.amount.value)
            if amt <= 0:
                await interaction.response.send_message(
                    embed=make_embed("Invalid Amount", "Amount must be > 0.", discord.Color.red()),
                    ephemeral=True
                )
                return
        except ValueError:
            await interaction.response.send_message(
                embed=make_embed("Invalid Input", "Enter a valid number.", discord.Color.red()),
                ephemeral=True
            )
            return

        bal = await get_balance(self.user.id)
        if bal < amt:
            await interaction.response.send_message(
                embed=make_embed("Insufficient Balance", f"You only have {bal} RBX.", discord.Color.red()),
                ephemeral=True
            )
            return

        try:
            active_operations.add(self.user.id)
            ch = await interaction.guild.create_text_channel(
                f"withdraw-{self.user.name}",
                overwrites={
                    interaction.guild.default_role: discord.PermissionOverwrite(view_channel=False),
                    self.user: discord.PermissionOverwrite(view_channel=True),
                    interaction.guild.get_role(ADMIN_ROLE_ID): discord.PermissionOverwrite(view_channel=True)
                }
            )

            req_channel = interaction.guild.get_channel(REQUEST_CHANNEL_ID)
            embed = make_embed(
                "Withdraw Request",
                f"User: {self.user.mention}\nAmount: **{amt} RBX**\nRoblox: `{self.roblox.value}`\nTicket: {ch.mention}"
            )
            await req_channel.send(embed=embed, view=WithdrawAdminView(self.user, amt, self.roblox.value, ch.id))
            await interaction.response.send_message(embed=make_embed("Created", f"Ticket: {ch.mention}"), ephemeral=True)
        except Exception as e:
            active_operations.discard(self.user.id)
            await interaction.response.send_message(
                embed=make_embed("Error", f"Failed: {str(e)}", discord.Color.red()),
                ephemeral=True
            )

class WithdrawAdminView(discord.ui.View):
    def __init__(self, user, amount, roblox_username, channel_id):
        super().__init__(timeout=None)
        self.user = user
        self.amount = amount
        self.roblox_username = roblox_username
        self.channel_id = channel_id
        self.used = False

    async def interaction_check(self, interaction):
        if not is_admin(interaction.user):
            await interaction.response.send_message(
                embed=make_embed("Access Denied", "Admin only.", discord.Color.red()),
                ephemeral=True
            )
            return False
        return True

    @discord.ui.button(label="Accept", style=discord.ButtonStyle.green)
    async def accept(self, interaction, _):
        if self.used:
            await interaction.response.send_message(
                embed=make_embed("Already Processed", "Already handled.", discord.Color.red()),
                ephemeral=True
            )
            return
        self.used = True
        
        try:
            ch = interaction.guild.get_channel(self.channel_id)
            embed = make_embed("Withdraw Payment Method", "Select your payment method:")
            await ch.send(embed=embed, view=WithdrawMethodView(self.user, self.amount, self.roblox_username, self.channel_id))
            await interaction.response.send_message(embed=make_embed("Sent", "User is selecting method."), ephemeral=True)
        except Exception as e:
            self.used = False
            await interaction.response.send_message(
                embed=make_embed("Error", f"Failed: {str(e)}", discord.Color.red()),
                ephemeral=True
            )

    @discord.ui.button(label="Decline", style=discord.ButtonStyle.red)
    async def decline(self, interaction, _):
        if self.used:
            await interaction.response.send_message(
                embed=make_embed("Already Processed", "Already handled.", discord.Color.red()),
                ephemeral=True
            )
            return
        self.used = True
        active_operations.discard(self.user.id)
        
        try:
            await self.user.send(embed=make_embed("Withdrawal Declined", "Request declined.", discord.Color.red()))
        except discord.Forbidden:
            pass
        
        ch = interaction.guild.get_channel(self.channel_id)
        if ch:
            await ch.delete()
        await interaction.response.send_message(embed=make_embed("Declined", "Declined."), ephemeral=True)

class WithdrawMethodView(discord.ui.View):
    def __init__(self, user, amount, roblox_username, channel_id):
        super().__init__(timeout=None)
        self.user = user
        self.amount = amount
        self.roblox_username = roblox_username
        self.channel_id = channel_id
        self.used = False

    async def interaction_check(self, interaction):
        if interaction.user != self.user:
            await interaction.response.send_message(
                embed=make_embed("Access Denied", "Only requester.", discord.Color.red()),
                ephemeral=True
            )
            return False
        return True

    @discord.ui.button(label="Gamepass", style=discord.ButtonStyle.blurple)
    async def gamepass(self, interaction, _):
        if self.used:
            await interaction.response.send_message(
                embed=make_embed("Already Selected", "Already selected.", discord.Color.red()),
                ephemeral=True
            )
            return
        self.used = True
        await interaction.response.send_modal(WithdrawGamepassModal(self.user, self.amount, self.roblox_username, self.channel_id))

    @discord.ui.button(label="Group", style=discord.ButtonStyle.green)
    async def group(self, interaction, _):
        if self.used:
            await interaction.response.send_message(
                embed=make_embed("Already Selected", "Already selected.", discord.Color.red()),
                ephemeral=True
            )
            return
        self.used = True
        
        embed = make_embed("Group Funds", f"Join: {GROUP_LINK}\n\nIn group for **2+ weeks**?")
        await interaction.response.send_message(embed=embed, view=GroupEligibilityView(self.user, self.amount, self.roblox_username, self.channel_id))

class WithdrawGamepassModal(discord.ui.Modal, title="Your Gamepass Link"):
    link = discord.ui.TextInput(label="Gamepass URL", placeholder="Paste your gamepass link", required=True)

    def __init__(self, user, amount, roblox_username, channel_id):
        super().__init__()
        self.user = user
        self.amount = amount
        self.roblox_username = roblox_username
        self.channel_id = channel_id

    async def on_submit(self, interaction):
        try:
            req = interaction.guild.get_channel(REQUEST_CHANNEL_ID)
            embed = make_embed(
                "Gamepass Payment Request",
                f"User: {self.user.mention}\nRoblox: `{self.roblox_username}`\nAmount: **{self.amount} RBX**\nGamepass: {self.link.value}"
            )
            await req.send(embed=embed, view=AdminPayGamepassView(self.user, self.amount, self.channel_id))
            await interaction.response.send_message(embed=make_embed("Submitted", "Waiting for admin."), ephemeral=True)
        except Exception as e:
            await interaction.response.send_message(
                embed=make_embed("Error", f"Failed: {str(e)}", discord.Color.red()),
                ephemeral=True
            )

class AdminPayGamepassView(discord.ui.View):
    def __init__(self, user, amount, channel_id):
        super().__init__(timeout=None)
        self.user = user
        self.amount = amount
        self.channel_id = channel_id
        self.used = False

    async def interaction_check(self, interaction):
        if not is_admin(interaction.user):
            await interaction.response.send_message(
                embed=make_embed("Access Denied", "Admin only.", discord.Color.red()),
                ephemeral=True
            )
            return False
        return True

    @discord.ui.button(label="I Have Paid", style=discord.ButtonStyle.green)
    async def paid(self, interaction, _):
        if self.used:
            await interaction.response.send_message(
                embed=make_embed("Already Processed", "Already handled.", discord.Color.red()),
                ephemeral=True
            )
            return
        self.used = True
        
        try:
            success = await remove_balance(self.user.id, self.amount)
            if not success:
                await interaction.response.send_message(
                    embed=make_embed("Insufficient Balance", f"{self.user.mention} doesn't have enough.", discord.Color.red()),
                    ephemeral=True
                )
                self.used = False
                return

            with open(WITHDRAW_LOG, "a") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} - {self.user} (ID: {self.user.id}) withdrew {self.amount} RBX via Gamepass\n")
            
            active_operations.discard(self.user.id)
            
            try:
                await self.user.send(embed=make_embed("Withdrawal Complete", f"{self.amount} RBX paid via gamepass!", discord.Color.green()))
            except discord.Forbidden:
                pass
            
            await interaction.response.send_message(embed=make_embed("Done", f"Completed for {self.user.mention}."), ephemeral=True)
            
            ch = interaction.guild.get_channel(self.channel_id)
            if ch:
                await ch.delete()
        except Exception as e:
            self.used = False
            await interaction.response.send_message(
                embed=make_embed("Error", f"Failed: {str(e)}", discord.Color.red()),
                ephemeral=True
            )

class GroupEligibilityView(discord.ui.View):
    def __init__(self, user, amount, roblox_username, channel_id):
        super().__init__(timeout=None)
        self.user = user
        self.amount = amount
        self.roblox_username = roblox_username
        self.channel_id = channel_id
        self.used = False

    async def interaction_check(self, interaction):
        if interaction.user != self.user:
            await interaction.response.send_message(
                embed=make_embed("Access Denied", "Only requester.", discord.Color.red()),
                ephemeral=True
            )
            return False
        return True

    @discord.ui.button(label="✅ Yes", style=discord.ButtonStyle.green)
    async def yes(self, interaction, _):
        if self.used:
            await interaction.response.send_message(
                embed=make_embed("Already Selected", "Already responded.", discord.Color.red()),
                ephemeral=True
            )
            return
        self.used = True
        
        try:
            req = interaction.guild.get_channel(REQUEST_CHANNEL_ID)
            embed = make_embed(
                "Group Funds Payment Request",
                f"User: {self.user.mention}\nRoblox: `{self.roblox_username}`\nAmount: **{self.amount} RBX**\n\nPay via group funds."
            )
            await req.send(embed=embed, view=AdminPayGroupView(self.user, self.amount, self.channel_id))
            await interaction.response.send_message(embed=make_embed("Submitted", "Waiting for admin."), ephemeral=True)
        except Exception as e:
            self.used = False
            await interaction.response.send_message(
                embed=make_embed("Error", f"Failed: {str(e)}", discord.Color.red()),
                ephemeral=True
            )

    @discord.ui.button(label="❌ No", style=discord.ButtonStyle.red)
    async def no(self, interaction, _):
        if self.used:
            await interaction.response.send_message(
                embed=make_embed("Already Selected", "Already responded.", discord.Color.red()),
                ephemeral=True
            )
            return
        self.used = True
        
        active_operations.discard(self.user.id)
        
        try:
            await self.user.send(embed=make_embed("Ineligible for Group Funds", "You need to be in the group for 2+ weeks. Create a new request once eligible.", discord.Color.red()))
        except discord.Forbidden:
            pass
        
        ch = interaction.guild.get_channel(self.channel_id)
        if ch:
            await ch.delete()
        
        await interaction.response.send_message(embed=make_embed("Ticket Closed", "User not eligible."), ephemeral=True)
       
class AdminPayGroupView(discord.ui.View):
    def __init__(self, user, amount, channel_id):
        super().__init__(timeout=None)
        self.user = user
        self.amount = amount
        self.channel_id = channel_id
        self.used = False

    async def interaction_check(self, interaction):
        if not is_admin(interaction.user):
            await interaction.response.send_message(
                embed=make_embed("Access Denied", "Admin only.", discord.Color.red()),
                ephemeral=True
            )
            return False
        return True

    @discord.ui.button(label="I Have Paid", style=discord.ButtonStyle.green)
    async def paid(self, interaction, _):
        if self.used:
            await interaction.response.send_message(
                embed=make_embed("Already Processed", "Already handled.", discord.Color.red()),
                ephemeral=True
            )
            return
        self.used = True
        
        try:
            success = await remove_balance(self.user.id, self.amount)
            if not success:
                await interaction.response.send_message(
                    embed=make_embed("Insufficient Balance", f"{self.user.mention} doesn't have enough.", discord.Color.red()),
                    ephemeral=True
                )
                self.used = False
                return

            with open(WITHDRAW_LOG, "a") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} - {self.user} (ID: {self.user.id}) withdrew {self.amount} RBX via Group Funds\n")
            
            active_operations.discard(self.user.id)
            
            try:
                await self.user.send(embed=make_embed("Withdrawal Complete", f"{self.amount} RBX paid via group funds!", discord.Color.green()))
            except discord.Forbidden:
                pass
            
            await interaction.response.send_message(embed=make_embed("Done", f"Completed for {self.user.mention}."), ephemeral=True)
            
            ch = interaction.guild.get_channel(self.channel_id)
            if ch:
                await ch.delete()
        except Exception as e:
            self.used = False
            await interaction.response.send_message(
                embed=make_embed("Error", f"Failed: {str(e)}", discord.Color.red()),
                ephemeral=True
            )

# transfer mechanics
class TransferConfirmView(discord.ui.View):
    def __init__(self, sender, recipient, amount):
        super().__init__(timeout=60)
        self.sender = sender
        self.recipient = recipient
        self.amount = amount
        self.used = False

    async def interaction_check(self, interaction):
        if interaction.user != self.sender:
            await interaction.response.send_message(
                embed=make_embed("Access Denied", "Only sender.", discord.Color.red()),
                ephemeral=True
            )
            return False
        return True

    @discord.ui.button(label="✅ Confirm Transfer", style=discord.ButtonStyle.green)
    async def confirm(self, interaction, _):
        if self.used:
            await interaction.response.send_message(
                embed=make_embed("Already Processed", "Already handled.", discord.Color.red()),
                ephemeral=True
            )
            return
        self.used = True

        try:
            success = await remove_balance(self.sender.id, self.amount)
            if not success:
                await interaction.response.send_message(
                    embed=make_embed("Insufficient Balance", "Not enough RBX.", discord.Color.red()),
                    ephemeral=True
                )
                self.used = False
                active_operations.discard(self.sender.id)
                return

            await add_balance(self.recipient.id, self.amount)

            with open(TRANSFER_LOG, "a") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} - {self.sender} (ID: {self.sender.id}) transferred {self.amount} RBX to {self.recipient} (ID: {self.recipient.id})\n")
            
            active_operations.discard(self.sender.id)
            
            try:
                await self.sender.send(embed=make_embed("Transfer Complete", f"Sent {self.amount} RBX to {self.recipient.name}.", discord.Color.green()))
            except discord.Forbidden:
                pass

            try:
                await self.recipient.send(embed=make_embed("RBX Received", f"Received {self.amount} RBX from {self.sender.name}.", discord.Color.green()))
            except discord.Forbidden:
                pass
            
            await interaction.response.send_message(
                embed=make_embed("Transfer Complete", f"Transferred {self.amount} RBX to {self.recipient.mention}.", discord.Color.green()),
                ephemeral=True
            )
        except Exception as e:
            self.used = False
            active_operations.discard(self.sender.id)
            await interaction.response.send_message(
                embed=make_embed("Error", f"Failed: {str(e)}", discord.Color.red()),
                ephemeral=True
            )

    @discord.ui.button(label="❌ Cancel", style=discord.ButtonStyle.red)
    async def cancel(self, interaction, _):
        if self.used:
            return
        self.used = True
        active_operations.discard(self.sender.id)
        await interaction.response.send_message(
            embed=make_embed("Cancelled", "Transfer cancelled.", discord.Color.orange()),
            ephemeral=True
        )

# bot commands
@bot.tree.command(name="account", description="View your RBX account")
async def account(interaction: discord.Interaction):
    try:
        await interaction.response.defer()
        bal = await get_balance(interaction.user.id)
        embed = make_embed("Account Panel", f"💰 Balance: **{bal} RBX**\n\nUse the buttons below.")
        await interaction.followup.send(embed=embed, view=AccountView(interaction.user.id))
    except Exception as e:
        try:
            await interaction.followup.send(
                embed=make_embed("Error", f"Failed: {str(e)}", discord.Color.red()),
                ephemeral=True
            )
        except:
            pass

@bot.tree.command(name="setbalance", description="[Admin] Set a user's balance")
@app_commands.describe(user="The user", amount="New balance amount")
async def setbalance(interaction: discord.Interaction, user: discord.Member, amount: int):
    if not is_admin(interaction.user):
        await interaction.response.send_message(
            embed=make_embed("Access Denied", "Admin only.", discord.Color.red()),
            ephemeral=True
        )
        return

    if amount < 0:
        await interaction.response.send_message(
            embed=make_embed("Invalid Amount", "Cannot be negative.", discord.Color.red()),
            ephemeral=True
        )
        return

    try:
        async with balance_lock:
            data = load_balances()
            data[str(user.id)] = amount
            save_balances(data)
        
        await interaction.response.send_message(
            embed=make_embed("Balance Updated", f"Set {user.mention}'s balance to {amount} RBX.", discord.Color.green()),
            ephemeral=True
        )
    except Exception as e:
        await interaction.response.send_message(
            embed=make_embed("Error", f"Failed: {str(e)}", discord.Color.red()),
            ephemeral=True
        )

@bot.tree.command(name="close", description="[Admin] Close the current ticket")
async def close(interaction: discord.Interaction):
    if not is_admin(interaction.user):
        await interaction.response.send_message(
            embed=make_embed("Access Denied", "Admin only.", discord.Color.red()),
            ephemeral=True
        )
        return

    channel = interaction.channel
    if not isinstance(channel, discord.TextChannel):
        await interaction.response.send_message(
            embed=make_embed("Invalid Channel", "This is not a text channel.", discord.Color.red()),
            ephemeral=True
        )
        return

    if not (channel.name.startswith("deposit-") or channel.name.startswith("withdraw-")):
        await interaction.response.send_message(
            embed=make_embed("Not a Ticket", "This is not a ticket channel.", discord.Color.red()),
            ephemeral=True
        )
        return

    try:
        for member in channel.members:
            if not is_admin(member) and member != interaction.guild.me:
                active_operations.discard(member.id)
                try:
                    if channel.name.startswith("deposit-"):
                        await member.send(embed=make_embed("Deposit Failed", "Your deposit ticket was closed by an admin.", discord.Color.red()))
                    else:
                        await member.send(embed=make_embed("Withdrawal Failed", "Your withdrawal ticket was closed by an admin.", discord.Color.red()))
                except discord.Forbidden:
                    pass

        await interaction.response.send_message(
            embed=make_embed("Ticket Closing", "This ticket will be deleted in 3 seconds.", discord.Color.orange()),
            ephemeral=False
        )
        await asyncio.sleep(3)
        await channel.delete()
    except Exception as e:
        await interaction.response.send_message(
            embed=make_embed("Error", f"Failed: {str(e)}", discord.Color.red()),
            ephemeral=True
        )

@bot.event
async def on_ready():
    await bot.tree.sync()
    balances = load_balances()
    print(f"✅ Logged in as {bot.user}")
    print(f"📊 Loaded {len(balances)} user balances")

bot.run(TOKEN)

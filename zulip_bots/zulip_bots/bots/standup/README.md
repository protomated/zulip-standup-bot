# Zulip Standup Bot

A production-ready bot for automating daily team standups in Zulip. Features automated scheduling, multi-timezone support, AI-powered summaries, and SQLite persistence.

## 🎯 Features

- **Automated Scheduling**: Daily prompts, reminders, and summaries
- **Multi-timezone Support**: Each user can set their own timezone
- **AI-Powered Summaries**: Uses DeepSeek V4.1 Flash on Novita AI (or Groq) for intelligent team summaries
- **SQLite Persistence**: Reliable data storage with automatic cleanup
- **Production Ready**: Error handling, logging, health checks
- **Easy Deployment**: Docker and CapRover support

## 🚀 Quick Start

### 1. Setup in Zulip Channel

```
/standup setup
```

This activates standup with default times (09:30 prompt, 11:45 reminder, 12:45 summary in UTC).

### 2. Customize Schedule

```
/standup setup 09:30 11:45 13:00
/standup config times 08:00 10:00 12:00
```

### 3. Set Personal Timezone

```
/standup timezone America/New_York
```

## 📋 Commands

### Setup Commands
- `/standup setup` - Activate with default times
- `/standup setup HH:MM` - Custom prompt time
- `/standup setup HH:MM HH:MM HH:MM` - Custom prompt, reminder, cutoff

Running setup again refreshes the participants and keeps saved settings, changing only the times you give.

### Management
- `/standup status` - Check configuration and next scheduled times
- `/standup pause` - Temporarily pause standups
- `/standup resume` - Resume paused standups
- `/standup participants` - List who is in the standup
- `/standup remove @user` - Remove someone from the standup (setup won't add them back)
- `/standup add @user` - Add a channel subscriber, or undo a removal
- `/standup timezone <tz>` - Set your timezone

### Configuration
- `/standup config prompt_time HH:MM` - When to send prompts
- `/standup config reminder_time HH:MM` - When to send reminders
- `/standup config cutoff_time HH:MM` - When to post summary
- `/standup config times HH:MM HH:MM HH:MM` - Set all at once
- `/standup config days weekdays` - Set which days to run
- `/standup config holidays US` - Set holiday country (Nigeria/US)
- `/standup config skip_holidays false` - Disable holiday skipping

### Utilities
- `/standup history [days]` - View recent history
- `/standup search <term>` - Search past responses
- `/standup debug` - Show technical details
- `/standup test-prompt` - Send test prompt immediately

## 🔄 How It Works

1. **Setup**: When setting up standup, the bot automatically identifies human participants (excluding bots)
2. **Daily Prompt** (e.g., 09:30): Bot sends smart prompts asking about work since the last standup day
3. **Interactive Questions**: Users respond and get follow-up questions about today's plans and blockers
4. **Reminder** (e.g., 11:45): Non-responders get a friendly reminder
5. **Summary** (e.g., 12:45): AI-generated summary posted to the channel

### 🧠 Smart Prompts
- **Dynamic Questions**: Instead of always asking "yesterday", prompts adapt based on configured days
- **Weekend Awareness**: If running Mon-Fri only, Monday prompts ask about "last Friday"
- **Holiday Handling**: Automatically calculates the actual last standup day
- **Examples**:
  - Regular day: "What did you work on yesterday?"
  - After weekend: "What did you work on last Friday?"
  - After gap: "What did you work on last Tuesday?"

### 🎉 Holiday Support
- **Automatic Holiday Detection**: Built-in support for Nigeria and United States holidays
- **Smart Skipping**: Automatically skips standups on official holidays
- **Configurable**: Enable/disable holiday skipping per channel
- **Country Selection**: Choose between Nigeria and US holiday calendars
- **Examples**:
  - Nigerian Independence Day (Oct 1) - automatically skipped
  - US Independence Day (July 4) - automatically skipped
  - After holiday: "What did you work on last Wednesday?" (before the holiday)

### Smart Participant Detection
- Automatically excludes bots from standup participants
- Only includes human users in daily prompts and reminders
- Maintains accurate participant counts and statistics
- Before each prompt, removes anyone who is deactivated or has left the channel
- New or returning subscribers are not added automatically: use `/standup add @user`

## 🏗️ Architecture

### Database Schema
- **channels**: Stream configuration and settings
- **channel_participants**: Team members for each channel
- **channel_exclusions**: People removed with `/standup remove`
- **standup_responses**: User responses with completion tracking
- **standup_prompts**: Daily prompt tracking and pending responses
- **users**: User preferences and timezones

### Scheduler
- APScheduler with cron triggers for precise timing
- Timezone-aware scheduling per channel
- Automatic job persistence and recovery
- Daily maintenance and cleanup

### AI Integration
- Novita AI / Groq (OpenAI-compatible) for fast, cost-effective summaries
- Fallback to manual summaries when AI unavailable
- Intelligent parsing of team responses

## 🔧 Configuration

### Environment Variables

**Required:**
```bash
ZULIP_EMAIL=standup-bot@your-zulip.com
ZULIP_API_KEY=your_api_key
ZULIP_SITE=https://your-zulip.com
```

**Optional:**
```bash
# AI Summaries
NOVITA_API_KEY=your_novita_key
LLM_MODEL=deepseek/deepseek-v4.1-flash
# or: GROQ_API_KEY=gsk_your_groq_key

# Database
SQLITE_DB_PATH=./data/standup.db

# Defaults
DEFAULT_TIMEZONE=Africa/Lagos
DEFAULT_PROMPT_TIME=09:30
DEFAULT_CUTOFF_TIME=12:45
DEFAULT_REMINDER_TIME=11:45
LOG_LEVEL=INFO
```

## 🐳 Deployment

### Local Development

1. Install dependencies:
```bash
./tools/provision
```

2. Set environment variables in `.env`

3. Run the bot:
```bash
python run_standup_bot.py
```

### Docker

```bash
# Build and run
docker-compose -f docker-compose.standup.yml up -d

# View logs
docker-compose -f docker-compose.standup.yml logs -f
```

### CapRover

1. Create a new app in CapRover
2. Set environment variables in the app settings
3. Deploy from Git repository
4. The `captain-definition` file will handle the build

## 🔍 Monitoring

### Health Check
The bot includes a health endpoint at `http://localhost:5002/health`

### Logging
- Structured logging with timestamps
- Configurable log levels (DEBUG, INFO, WARNING, ERROR)
- Automatic log rotation in production

### Debug Tools
- `/standup debug` - Shows scheduler status and job details
- Database query logging
- Performance metrics for database operations

## 🛠️ Maintenance

### Automatic Cleanup
- Old standup data (>90 days) is automatically cleaned up
- Daily maintenance runs at 02:00 UTC
- Database optimization and job rescheduling

### Manual Cleanup
```python
import zulip_bots.bots.standup.database as db
db.cleanup_old_data(days_to_keep=30)
```

## 🔒 Security

- Non-root user in Docker containers
- SQL injection protection with parameterized queries
- Rate limiting and input validation
- Secure API key handling

## 📊 Performance

- SQLite with WAL mode for better concurrency
- Connection pooling for database efficiency
- Threaded job execution for non-blocking operations
- Optimized queries with proper indexing

## 🐛 Troubleshooting

### Bot Not Responding
1. Check `/standup debug` for scheduler status
2. Verify environment variables are set
3. Check database connectivity
4. Review logs for errors

### Prompts Not Sent
1. Verify channel is active: `/standup status`
2. Check timezone configuration
3. Ensure participants are added to channel
4. Use `/standup test-prompt` to test manually

### AI Summaries Not Working
1. Verify `NOVITA_API_KEY` (or `GROQ_API_KEY`) is set
2. Check API key has sufficient credits
3. Bot will fall back to manual summaries

### Database Issues
1. Check `SQLITE_DB_PATH` permissions
2. Ensure data directory exists and is writable
3. Database will auto-initialize on first run

## 📈 Performance Tuning

For large teams (50+ people):
- Consider increasing APScheduler thread pool size
- Monitor database performance and add indexes if needed
- Use log aggregation for better monitoring
- Consider database backups for critical data

## 🤝 Contributing

1. Fork the repository
2. Create a feature branch
3. Add tests for new functionality
4. Ensure all tests pass
5. Submit a pull request

## 📄 License

This project is licensed under the MIT License - see the LICENSE file for details.

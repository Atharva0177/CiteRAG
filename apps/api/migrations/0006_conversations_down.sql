-- 0006_conversations down: drop messages first, then conversations (reverse dependency order).
DROP TABLE IF EXISTS messages;
DROP TABLE IF EXISTS conversations;
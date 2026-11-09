# API contracts

Pydantic v2 write contracts reject extra identity fields and binary floating monetary inputs. Read contracts serialize exact decimals as strings. Tenant/actor identity is supplied by server context. Financial schemas remain separate from database mappings; PostgreSQL constraints enforce relational integrity independently.

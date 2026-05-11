# Agent OS Guide

A lightweight system for defining and managing your coding standards in AI-powered development.

## Overview

Agent OS fills the gap between your codebase's tribal knowledge and AI agents. It discovers, documents, and injects your coding standards so agents work aligned with your conventions.

### Key benefits

- **Standards management** — Maintain coding standards across all agentic work
- **Legacy codebase support** — Bring pre-AI codebases into the modern era
- **Better spec shaping** — Enhanced shaping questions help create stronger specs
- **Team alignment** — Keep your entire organization aligned on a spec-driven approach

## Table of Contents

1. **[Installation](./1-Installation/)** — Set up Agent OS in your project
   - Base installation (home directory)
   - Project installation
   - Configuration options

2. **[File Structure](./2-File-Structure/)** — Understand the directory layout
   - Base and project installations
   - Directory purposes
   - What to commit

3. **[What Are Standards?](./3-What-Are-Standards/)** — Learn about coding standards
   - Where standards live
   - How to write effective standards
   - Managing the standards index

4. **[Standards vs Skills](./4-Standards-vs-Skills/)** — Understand the difference
   - When to use standards vs skills
   - Converting between them
   - Combining standards and skills

5. **[AgentOS Workflow](./5-AgentOS-Workflow/)** — Master the workflow
    - [Discover Standards](./5-AgentOS-Workflow/Discover-Standards.md) — Extract patterns from your code
    - [Inject Standards](./5-AgentOS-Workflow/Inject-Standards.md) — Deploy standards into context
    - [Shape Spec](./5-AgentOS-Workflow/Shape-Spec.md) — Structure work planning

6. **[Profiles](./6-Profiles/)** — Maintain different standards sets for different project types## Quick Start

### 1. Install Agent OS

```bash
cd ~
git clone https://github.com/buildermethods/agent-os.git && rm -rf ~/agent-os/.git
cd /path/to/your/project
~/agent-os/scripts/project-install.sh
```

### 2. Discover Your Standards

```
/discover-standards
```

### 3. Inject When Needed

```
/inject-standards
```

## Works with any tool

Agent OS is designed primarily for Claude Code, but works with any AI coding tool:

- **Claude Code** (recommended) — Full integration with slash commands
- Cursor
- Windsurf
- Codex
- Any AI coding assistant that can read files

## For more information

Visit [buildermethods.com/agent-os](https://buildermethods.com/agent-os)

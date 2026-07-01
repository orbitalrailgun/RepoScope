from __future__ import annotations

from pydantic import BaseModel, Field, model_validator


class KnownOrgs(BaseModel):
    github: list[str] = Field(default_factory=list)
    gitlab: list[str] = Field(default_factory=list)
    bitbucket: list[str] = Field(default_factory=list)


class Employee(BaseModel):
    name: str
    usernames: list[str] = Field(default_factory=list)
    emails: list[str] = Field(default_factory=list)


class CompanyProfile(BaseModel):
    """Search-relevant facts about a company, used to seed dork generation.

    Employee data is sensitive PII collected for a legitimate defensive OSINT purpose
    (attack-surface monitoring of a company's own staff) - keep local profile files
    with employee data out of version control (see .gitignore: profiles/local/).
    """

    name: str
    aliases: list[str] = Field(default_factory=list)
    brands: list[str] = Field(default_factory=list)
    domains: list[str] = Field(default_factory=list)
    email_patterns: list[str] = Field(default_factory=list)
    known_orgs: KnownOrgs = Field(default_factory=KnownOrgs)
    employees: list[Employee] = Field(default_factory=list)
    exclude_keywords: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _require_some_identifying_signal(self) -> "CompanyProfile":
        if not (self.name or self.aliases or self.domains):
            raise ValueError("profile must define at least a name, alias, or domain to search on")
        return self

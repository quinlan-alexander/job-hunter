"""
certs.py: the certifications the cert check knows about.

For each cert:
  "names":  patterns that mean a posting mentions the cert by name (regular expressions, any case)
  "skills": the skills from skills.py the cert proves, which the app adds to yours to see what changes

To add a cert, copy one entry and change it. Every skill must be spelled exactly as in skills.py.
"""

GOOD_MATCH = 70  # a match score at or above this counts as a strong match

CERTS = {
    "DP-600: Fabric Analytics Engineer (Microsoft)": {
        "names": [r"\bdp-?600\b", r"fabric analytics engineer associate"],
        "skills": ["Microsoft Fabric", "Power BI", "DAX", "Data warehousing", "Data modeling", "T-SQL", "Spark"],
    },
    "DP-700: Fabric Data Engineer (Microsoft)": {
        "names": [r"\bdp-?700\b", r"fabric data engineer associate"],
        "skills": ["Microsoft Fabric", "Spark", "ETL / data pipelines", "Data warehousing", "T-SQL"],
    },
    "PL-300: Power BI Data Analyst (Microsoft)": {
        "names": [r"\bpl-?300\b", r"power bi data analyst associate"],
        "skills": ["Power BI", "DAX", "Data modeling"],
    },
    "SnowPro Core (Snowflake)": {
        "names": [r"\bsnowpro\b"],
        "skills": ["Snowflake", "Data warehousing", "SQL"],
    },
    "AWS Certified Data Engineer – Associate": {
        "names": [r"aws certified data engineer", r"\bdea-c01\b"],
        "skills": ["AWS", "Redshift", "ETL / data pipelines", "Spark", "Data warehousing"],
    },
    "Databricks Certified Data Engineer Associate": {
        "names": [r"databricks certifi"],
        "skills": ["Databricks", "Spark", "ETL / data pipelines", "Data warehousing"],
    },
    "Google Cloud Professional Data Engineer": {
        "names": [r"google (cloud )?(certified )?professional data engineer", r"gcp professional data engineer"],
        "skills": ["GCP", "BigQuery", "ETL / data pipelines", "Data warehousing"],
    },
    "dbt Analytics Engineering (dbt Labs)": {
        "names": [r"dbt (analytics engineering )?certifi", r"dbt certified"],
        "skills": ["dbt", "Data modeling", "Git", "Data quality"],
    },
}

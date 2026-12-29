"""
skills.py: the skills the app looks for, in your resume AND in every job posting.

Each line is:   "Skill name": [patterns that count as that skill]

The patterns are regular expressions, matched without caring about upper/lower case.
  \b  means "edge of a word", so r"\bdbt\b" matches "dbt" but not "dbtools"
  ?   means "the thing before me is optional", so r"\bpower ?bi\b" matches "Power BI" and "PowerBI"
To track a new skill, add a line. To catch another spelling, add a pattern to its list.
"""

SKILLS = {
    # ---- Languages ----
    "Python": [r"\bpython\b"],
    "SQL": [r"\bsql\b"],
    "T-SQL": [r"\bt-?sql\b", r"\btransact-sql\b"],
    "R": [r"(?<![\w&/'-])R(?![\w&/'-])"],  # just the letter R, so it's matched case-sensitively (see below)
    "Java": [r"\bjava\b(?!\s*script)"],
    "Scala": [r"\bscala\b"],
    "PL/SQL": [r"\bpl\s?/?\s?sql\b"],
    "JavaScript": [r"\bjavascript\b", r"\btypescript\b", r"\breact(\.?js)?\b(?!\s+(to|quickly)\b)"],
    "HTML/CSS": [r"\bhtml5?\b", r"\bcss3?\b"],
    "C#/.NET": [r"\bc#", r"(?<!\w)\.net\b"],
    "C++": [r"\bc\+\+"],

    # ---- Python libraries ----
    "pandas": [r"\bpandas\b"],
    "scikit-learn": [r"\bscikit-learn\b", r"\bsklearn\b"],

    # ---- Databases and data platforms ----
    "SQL Server": [r"\bsql server\b", r"\bmssql\b", r"\bms sql\b"],
    "Snowflake": [r"\bsnowflake\b"],
    "PostgreSQL": [r"\bpostgres(ql)?\b"],
    "MySQL": [r"\bmysql\b"],
    "Oracle": [r"\boracle\b"],
    "Oracle APEX": [r"\bapex\b", r"\boracle application express\b"],
    "Oracle E-Business Suite": [r"\be-business suite\b", r"\boracle ebs\b"],
    "Sybase": [r"\bsybase\b"],
    "DB2": [r"\bdb2\b"],
    "NoSQL": [r"\bnosql\b", r"\bmongodb\b", r"\bdynamodb\b", r"\bcassandra\b"],
    "Hadoop": [r"\bhadoop\b", r"\bhive\b"],
    "Databricks": [r"\bdatabricks\b"],
    "Spark": [r"\bspark\b", r"\bpyspark\b"],
    "BigQuery": [r"\bbigquery\b"],
    "Redshift": [r"\bredshift\b"],
    "Microsoft Fabric": [r"\bmicrosoft fabric\b", r"\bfabric\b", r"\bonelake\b"],

    # ---- Cloud ----
    "Azure": [r"\bazure\b"],
    "AWS": [r"\baws\b", r"\bamazon web services\b"],
    "GCP": [r"\bgcp\b", r"\bgoogle cloud\b"],

    # ---- Pipelines and orchestration ----
    "ETL / data pipelines": [r"\betl\b", r"\belt\b", r"\bdata pipelines?\b"],
    "Airflow": [r"\bairflow\b"],
    "dbt": [r"\bdbt\b"],
    "SSIS": [r"\bssis\b"],
    "Azure Data Factory": [r"\bazure data factory\b", r"\badf\b"],
    "Kafka": [r"\bkafka\b"],
    "Flink": [r"\bflink\b"],
    "Informatica": [r"\binformatica\b", r"\biics\b", r"\bidmc\b"],
    "Talend": [r"\btalend\b"],
    "Dagster": [r"\bdagster\b"],
    "Fivetran": [r"\bfivetran\b"],
    "AWS Glue": [r"\b(aws|amazon) glue\b"],

    # ---- Modeling and data quality ----
    "Data modeling": [r"\bdata model(l)?ing\b", r"\bdimensional model", r"\bstar[- ]schema\b", r"\bkimball\b"],
    "Data warehousing": [r"\bdata warehous", r"\blakehouse\b"],
    "Stored procedures": [r"\bstored procedures?\b"],
    "Data quality": [r"\bdata[- ]quality\b", r"\bdata validation\b"],

    # ---- BI and reporting ----
    "Power BI": [r"\bpower ?bi\b"],
    "DAX": [r"\bdax\b"],
    "Tableau": [r"\btableau\b"],
    "Looker": [r"\blooker\b"],
    "SSRS": [r"\bssrs\b", r"\bsql server reporting services\b"],
    "SSAS": [r"\bssas\b", r"\bsql server analysis services\b"],
    "BI Publisher": [r"\bb[il] publisher\b"],
    "Qlik": [r"\bqlik(view|sense)?\b"],
    "Alteryx": [r"\balteryx\b"],
    "OneStream": [r"\bonestream\b"],
    "Excel": [r"\bexcel\b(?!\s+(in|at|as)\b)"],  # skips the verb, as in "you will excel at"

    # ---- Engineering practices ----
    "Git": [r"\bgit\b", r"\bgithub\b", r"\bgitlab\b"],
    "CI/CD": [r"\bci/cd\b", r"\bcontinuous integration\b"],
    "Docker": [r"\bdocker\b"],
    "Kubernetes": [r"\bkubernetes\b", r"\bk8s\b"],
    "Terraform": [r"\bterraform\b"],
    "Distributed systems": [r"\bdistributed (data )?(systems?|computing|processing)\b"],
    "APIs": [r"\brest(ful)? apis?\b", r"\bapis?\b"],
    "Machine learning": [r"\bmachine learning\b"],
    "Statistics": [r"\bstatistic(s|al)\b"],
}

# Skills whose patterns must match upper/lower case exactly (otherwise "r" would match everywhere)
CASE_SENSITIVE = {"R"}

import streamlit as st
import mysql.connector
import pandas as pd
import re
from typing import Dict, List, Tuple, Optional

class NLQueryProcessor:
    """Natural Language Query Processor for MySQL"""
    
    def __init__(self):
        # Keywords mapping for SQL operations
        self.select_keywords = ['show', 'get', 'find', 'list', 'display', 'select']
        self.count_keywords = ['count', 'how many', 'number of', 'total']
        self.filter_keywords = ['where', 'with', 'having', 'that have', 'whose']
        self.order_keywords = ['order by', 'sort by', 'arrange by', 'sorted', 'ordered']
        self.limit_keywords = ['limit', 'top', 'first', 'last']
        
        # Enhanced join-related keywords and patterns
        self.join_keywords = [
            'join', 'with', 'and their', 'related', 'connected to', 'along with',
            'including', 'together with', 'combined with', 'matched with',
            'corresponding', 'associated', 'linked to', 'belonging to'
        ]
        
        # Relationship description patterns
        self.relationship_patterns = [
            # Direct relationships
            (r'(\w+)(?:\'s| of the) (\w+)', '{} JOIN {} ON'),
            (r'(\w+) and (?:their|its) (\w+)', '{} JOIN {} ON'),
            (r'(\w+) (?:with|including) (?:their|its) (\w+)', '{} LEFT JOIN {} ON'),
            
            # Specific relationship types
            (r'(\w+) belonging to (\w+)', '{} INNER JOIN {} ON'),
            (r'(\w+) associated with (\w+)', '{} INNER JOIN {} ON'),
            (r'all (\w+) (?:and|with) (?:their|its) (\w+)', '{} LEFT JOIN {} ON'),
            (r'(\w+) matched with (\w+)', '{} INNER JOIN {} ON'),
            
            # Complex relationships
            (r'(\w+) and corresponding (\w+)', '{} INNER JOIN {} ON'),
            (r'(\w+) together with (?:all|any) (\w+)', '{} LEFT JOIN {} ON'),
            (r'(\w+) linked to (\w+)', '{} INNER JOIN {} ON'),
        ]
        
        # Table relationships cache
        self.table_relationships = {}
        
        # Common column patterns
        self.comparison_patterns = {
            r'greater than (\d+)': '> {}',
            r'more than (\d+)': '> {}',
            r'less than (\d+)': '< {}',
            r'fewer than (\d+)': '< {}',
            r'equal to (\d+)': '= {}',
            r'equals (\d+)': '= {}',
            r'is (\d+)': '= {}',
            r'above (\d+)': '> {}',
            r'below (\d+)': '< {}',
            r'between (\d+) and (\d+)': 'BETWEEN {} AND {}'
        }
    
    def parse_natural_language(self, query: str, table_info: Dict) -> str:
        """Convert natural language query to SQL"""
        query = query.lower().strip()
        
        # Initialize table relationships if not already done
        if not self.table_relationships:
            self.table_relationships = self._detect_table_relationships(table_info)
        
        # Determine operation type - COUNT only if explicitly asking for count
        if self._is_count_query(query):
            return self._build_count_query(query, table_info)
        else:
            return self._build_select_query(query, table_info)
    
    def _is_count_query(self, query: str) -> bool:
        """Determine if query is asking for a count"""
        # Only consider it a count query if it starts with count keywords or explicitly asks for counting
        count_starters = ['count', 'how many', 'number of', 'total number']
        for starter in count_starters:
            if query.startswith(starter) or f"what is the {starter}" in query:
                return True
        return False
    
    def _build_join_clause(self, primary_table: str, joins: List[Tuple[str, str, str]], query: str) -> str:
        """Build JOIN clause from relationship information"""
        if not joins:
            return ""
            
        join_clauses = []
        seen_tables = {primary_table}
        
        # Sort joins to ensure proper order (handle indirect joins correctly)
        processed_joins = []
        remaining_joins = joins.copy()
        
        while remaining_joins:
            found_one = False
            for join in remaining_joins[:]:
                related_table, from_col, to_col = join
                
                # Check if we can add this join (one of the tables must be already seen)
                if related_table in seen_tables or any(j[0] in seen_tables for j in remaining_joins):
                    processed_joins.append(join)
                    remaining_joins.remove(join)
                    seen_tables.add(related_table)
                    found_one = True
                    
            if not found_one and remaining_joins:
                # If we couldn't process any joins but still have some left,
                # just add the first one (might happen with circular relationships)
                processed_joins.append(remaining_joins[0])
                seen_tables.add(remaining_joins[0][0])
                remaining_joins.pop(0)
        
        # Build the join clauses
        for related_table, from_col, to_col in processed_joins:
            # Determine join type based on natural language cues
            join_type = "LEFT JOIN" if any(kw in query for kw in ["all", "any", "every"]) else "INNER JOIN"
            
            join_clause = f"{join_type} {related_table} ON "
            
            # Determine which table is on which side of the join
            if related_table in seen_tables:
                join_clause += f"{primary_table}.{from_col} = {related_table}.{to_col}"
            else:
                join_clause += f"{related_table}.{to_col} = {primary_table}.{from_col}"
            
            join_clauses.append(join_clause)
        
        return " ".join(join_clauses)

    def _build_select_query(self, query: str, table_info: Dict) -> str:
        """Build SELECT query with simplified, focused logic"""
        
        # Step 1: Find the primary table and needed joins based on main subject
        primary_table, joins_needed = self._find_tables_for_query(query, table_info)
        
        # Step 2: Find specific columns mentioned
        columns_to_select = []
        for table in {primary_table} | {j[0] for j in joins_needed}:
            columns = self._find_columns_to_select(query, table, table_info)
            columns_to_select.extend([f"{table}.{col}" for col in columns])
        
        # Step 3: Build SELECT clause
        if columns_to_select:
            select_clause = f"SELECT {', '.join(columns_to_select)}"
        else:
            select_clause = f"SELECT {primary_table}.*"
        
        # Step 4: Build FROM clause
        from_clause = f"FROM {primary_table}"
        
        # Step 5: Build JOIN clause
        join_clause = self._build_join_clause(primary_table, joins_needed, query)
        
        # Step 6: Build WHERE clause
        where_clause = self._build_where_clause(query, table_info[primary_table])
        
        # Step 7: Build ORDER BY clause
        order_clause = self._build_order_clause(query, table_info[primary_table])
        
        # Step 8: Build LIMIT clause
        limit_clause = self._build_limit_clause(query)
        
        # Combine all clauses
        sql_query = select_clause + " " + from_clause
        if join_clause:
            sql_query += " " + join_clause
        if where_clause:
            sql_query += " " + where_clause
        if order_clause:
            sql_query += " " + order_clause
        if limit_clause:
            sql_query += " " + limit_clause
        
        return sql_query
    
    def _find_tables_for_query(self, query: str, table_info: Dict) -> Tuple[str, List[Tuple[str, str, str]]]:
        """
        Find the primary table and any related tables needed for the query.
        Uses natural language understanding to identify table relationships.
        Returns (primary_table, [(related_table, from_col, to_col), ...])
        """
        # Generate table variations for each table
        table_variations = {}
        for table in table_info.keys():
            base = table.lower()
            singular = base.rstrip('s')
            plural = base if base.endswith('s') else base + 's'
            # Add common variations
            variations = {base, singular, plural}
            # Add word-break variations
            variations.update({v.replace('_', ' ') for v in variations})
            table_variations[table] = variations
        
        # Score tables based on context and relevance
        table_scores = {}
        query_words = query.lower().split()
        
        for table, variations in table_variations.items():
            score = 0
            
            # 1. Direct mention of table name or variations
            if any(var in query.lower() for var in variations):
                score += 10
                # Boost score if it's at the start of the query
                if any(query_words[0] == var for var in variations):
                    score += 5
            
            # 2. Column relevance scoring
            columns = table_info[table]
            column_mentions = sum(1 for col in columns 
                               if col.lower() in query.lower() 
                               or col.lower().replace('_', ' ') in query.lower())
            score += column_mentions * 2
            
            # 3. Context analysis
            # Look for relationship indicators near table names
            for var in variations:
                for join_word in self.join_keywords:
                    pattern = f"{var}.*{join_word}|{join_word}.*{var}"
                    if re.search(pattern, query.lower()):
                        score += 6
            
            # 4. Subject-verb analysis
            # Check if the table name is the subject of the query
            subject_indicators = ['show', 'get', 'find', 'list', 'display', 'select']
            for indicator in subject_indicators:
                if any(f"{indicator} {var}" in query.lower() for var in variations):
                    score += 4
            
            if score > 0:
                table_scores[table] = score
        
        # If no tables found, use heuristics
        if not table_scores:
            # Look for tables that have columns matching query terms
            for table, columns in table_info.items():
                matches = sum(1 for col in columns 
                            if any(word in col.lower() 
                                  for word in query_words))
                if matches > 0:
                    table_scores[table] = matches
        
        # Select primary table
        if not table_scores:
            primary_table = list(table_info.keys())[0]
            return primary_table, []
        
        primary_table = max(table_scores.keys(), key=lambda x: table_scores[x])
        
        # Find related tables for joins
        joins_needed = []
        related_table_scores = {k: v for k, v in table_scores.items() 
                              if k != primary_table and v > 3}  # Threshold for relevance
        
        for secondary_table in sorted(related_table_scores, 
                                    key=related_table_scores.get, 
                                    reverse=True):
            # Look for direct relationship
            if primary_table in self.table_relationships:
                direct_joins = [rel for rel in self.table_relationships[primary_table] 
                              if rel[0] == secondary_table]
                if direct_joins:
                    joins_needed.append(direct_joins[0])
                    continue
            
            # Look for reverse relationship
            if secondary_table in self.table_relationships:
                reverse_joins = [rel for rel in self.table_relationships[secondary_table] 
                               if rel[0] == primary_table]
                if reverse_joins:
                    # Reverse the relationship
                    rev = reverse_joins[0]
                    joins_needed.append((rev[0], rev[2], rev[1]))
                    continue
            
            # Look for indirect joins (maximum one intermediate table)
            shortest_path = None
            for middle_table in table_info.keys():
                if middle_table != primary_table and middle_table != secondary_table:
                    path1 = [rel for rel in self.table_relationships.get(primary_table, [])
                            if rel[0] == middle_table]
                    path2 = [rel for rel in self.table_relationships.get(middle_table, [])
                            if rel[0] == secondary_table]
                    
                    if path1 and path2:
                        if not shortest_path or len(path1) + len(path2) < len(shortest_path):
                            shortest_path = [path1[0], path2[0]]
            
            if shortest_path:
                joins_needed.extend(shortest_path)
        
        return primary_table, joins_needed
    
    def _find_columns_to_select(self, query: str, table: str, table_info: Dict) -> List[str]:
        """Find specific columns to select from the given table with intelligent context analysis"""
        
        if table not in table_info:
            return []
        
        columns = table_info[table]
        selected_columns = []
        
        # 1. Analyze query structure
        query_lower = query.lower()
        query_words = set(query_lower.split())
        
        # Generate table context variations
        table_variations = {
            table.lower(),
            table.lower().rstrip('s'),
            table.lower() + 's',
            table.lower().replace('_', ' '),
            table.lower().rstrip('s').replace('_', ' '),
            table.lower() + 's'.replace('_', ' ')
        }
        
        # 2. Look for explicit column mentions with table context
        for col in columns:
            col_lower = col.lower()
            col_parts = col_lower.split('_')
            
            # Generate column variations
            col_variations = {
                col_lower,
                ' '.join(col_parts),
                ''.join(col_parts)
            }
            
            # Check for explicit column mentions with table context
            for var in table_variations:
                for col_var in col_variations:
                    patterns = [
                        f"{var} {col_var}",
                        f"{col_var} of {var}",
                        f"{var}'s {col_var}",
                        f"{col_var} from {var}",
                        f"{var} {col_var}s"  # plural form
                    ]
                    if any(pattern in query_lower for pattern in patterns):
                        selected_columns.append(col)
                        break
        
        # 3. Analyze semantic context
        semantic_groups = {
            'identifier': {'id', 'code', 'key', 'number', 'no'},
            'name': {'name', 'title', 'label'},
            'description': {'description', 'details', 'info', 'about'},
            'quantity': {'count', 'amount', 'quantity', 'total'},
            'location': {'location', 'place', 'region', 'area'},
            'temporal': {'date', 'time', 'year', 'period'},
            'status': {'status', 'state', 'condition'},
            'type': {'type', 'category', 'kind', 'group'}
        }
        
        # Find semantic matches based on query context
        for col in columns:
            col_lower = col.lower()
            col_parts = set(col_lower.split('_'))
            
            # Check each semantic group
            for group_name, terms in semantic_groups.items():
                if col_parts & terms:  # If column parts intersect with semantic terms
                    # Look for related terms in query
                    if query_words & terms:
                        selected_columns.append(col)
        
        # 4. Handle relationship context
        if table in self.table_relationships:
            for related_table, from_col, to_col in self.table_relationships[table]:
                related_table_lower = related_table.lower()
                
                # Check if the related table is mentioned in the query
                if any(var in query_lower for var in table_variations):
                    if any(join_word in query_lower for join_word in self.join_keywords):
                        # Add key columns needed for the relationship
                        selected_columns.append(from_col)
                        
                        # Add descriptive columns if this looks like the main focus
                        main_cols = [col for col in columns if 'name' in col.lower() 
                                   or 'title' in col.lower() 
                                   or 'description' in col.lower()]
                        selected_columns.extend(main_cols)
        
        # 5. Ensure meaningful default selection
        if not selected_columns:
            # Try to find meaningful columns in this order:
            for col_type in ['name', 'title', 'description', 'id', 'code']:
                cols = [col for col in columns if col_type in col.lower()]
                if cols:
                    selected_columns.extend(cols)
                    break
            
            # If still nothing found, add primary key or first column
            if not selected_columns:
                if 'id' in columns:
                    selected_columns.append('id')
                elif 'code' in columns:
                    selected_columns.append('code')
                else:
                    selected_columns.append(columns[0])
        
        # Remove duplicates while preserving order
        selected_columns = list(dict.fromkeys(selected_columns))
        
        return selected_columns
    
    def _find_table_in_query(self, query: str, tables: List[str]) -> Optional[str]:
        """Find the most relevant table mentioned in the query"""
        # Look for exact matches first
        for table in tables:
            if table.lower() in query:
                return table
        
        # Look for plural/singular variations
        for table in tables:
            table_singular = table.lower().rstrip('s')
            table_plural = table.lower() + 's'
            if table_singular in query or table_plural in query:
                return table
        
        return None
    
    def _build_select_clause(self, query: str, columns: List[str]) -> str:
        """Build SELECT clause based on mentioned columns"""
        mentioned_columns = []
        
        # Check for specific column mentions
        for col in columns:
            col_variations = [
                col.lower(),
                col.lower().replace('_', ' '),
                col.lower().replace('_', ''),
            ]
            
            for variation in col_variations:
                if variation in query:
                    mentioned_columns.append(col)
                    break
        
        # Look for common patterns
        if 'names' in query or 'name' in query:
            name_cols = [col for col in columns if 'name' in col.lower()]
            mentioned_columns.extend(name_cols)
        
        if 'id' in query and not mentioned_columns:
            id_cols = [col for col in columns if 'id' in col.lower()]
            mentioned_columns.extend(id_cols)
        
        # Remove duplicates while preserving order
        mentioned_columns = list(dict.fromkeys(mentioned_columns))
        
        if mentioned_columns:
            return f"SELECT {', '.join(mentioned_columns)}"
        else:
            return "SELECT *"
    
    def _build_count_query(self, query: str, table_info: Dict) -> str:
        """Build COUNT query"""
        tables = list(table_info.keys())
        
        # Find mentioned table
        table = None
        for t in tables:
            if t.lower() in query or t.lower().rstrip('s') in query:
                table = t
                break
        
        if not table:
            table = tables[0]
        
        columns = table_info[table]
        
        # Build COUNT query
        sql_query = f"SELECT COUNT(*) as count FROM {table}"
        
        # Add WHERE clause if conditions exist
        where_clause = self._build_where_clause(query, columns)
        if where_clause:
            sql_query += " " + where_clause
        
        return sql_query
    
    def _build_where_clause(self, query: str, columns: List[str]) -> str:
        """Build WHERE clause from natural language"""
        conditions = []
        
        # Enhanced comparison patterns with better context detection
        comparison_patterns = [
            (r'(\w+)\s+(?:is\s+)?(?:greater than|more than|above|>\s*)(\d+(?:\.\d+)?)', '{} > {}'),
            (r'(\w+)\s+(?:is\s+)?(?:less than|fewer than|below|<\s*)(\d+(?:\.\d+)?)', '{} < {}'),
            (r'(\w+)\s+(?:is\s+)?(?:equal to|equals?|=\s*)(\d+(?:\.\d+)?)', '{} = {}'),
            (r'(\w+)\s+(?:is\s+)?(?:at least|>=\s*)(\d+(?:\.\d+)?)', '{} >= {}'),
            (r'(\w+)\s+(?:is\s+)?(?:at most|<=\s*)(\d+(?:\.\d+)?)', '{} <= {}'),
            (r'(\w+)\s+(?:is\s+)?between\s+(\d+(?:\.\d+)?)\s+and\s+(\d+(?:\.\d+)?)', '{} BETWEEN {} AND {}'),
            (r'(\w+)\s+(?:is\s+)?(?:like|contains?)\s+["\']([^"\']+)["\']', '{} LIKE \'%{}%\''),
            (r'(\w+)\s+(?:is\s+)?["\']([^"\']+)["\']', '{} = \'{}\''),
        ]
        
        for pattern, sql_template in comparison_patterns:
            matches = re.finditer(pattern, query, re.IGNORECASE)
            for match in matches:
                column_word = match.group(1)
                actual_col = self._find_matching_column(column_word, columns)
                
                if actual_col:
                    if 'BETWEEN' in sql_template:
                        condition = sql_template.format(actual_col, match.group(2), match.group(3))
                    elif 'LIKE' in sql_template:
                        condition = sql_template.format(actual_col, match.group(2))
                    else:
                        condition = sql_template.format(actual_col, match.group(2))
                    conditions.append(condition)
        
        # Handle special cases like "with population greater than"
        special_patterns = [
            (r'with\s+(\w+)\s+(?:greater than|more than|above)\s+(\d+(?:\.\d+)?)', '{} > {}'),
            (r'with\s+(\w+)\s+(?:less than|fewer than|below)\s+(\d+(?:\.\d+)?)', '{} < {}'),
            (r'with\s+(\w+)\s+(?:equal to|equals?)\s+(\d+(?:\.\d+)?)', '{} = {}'),
        ]
        
        for pattern, sql_template in special_patterns:
            matches = re.finditer(pattern, query, re.IGNORECASE)
            for match in matches:
                column_word = match.group(1)
                actual_col = self._find_matching_column(column_word, columns)
                
                if actual_col:
                    condition = sql_template.format(actual_col, match.group(2))
                    conditions.append(condition)
        
        if conditions:
            return "WHERE " + " AND ".join(conditions)
        
        return ""
    
    def _build_order_clause(self, query: str, columns: List[str]) -> str:
        """Build ORDER BY clause"""
        for keyword in self.order_keywords:
            if keyword in query:
                # Find column to order by
                for col in columns:
                    if col.lower() in query:
                        direction = "DESC" if "descending" in query or "desc" in query else "ASC"
                        return f"ORDER BY {col} {direction}"
        return ""
    
    def _build_limit_clause(self, query: str) -> str:
        """Build LIMIT clause"""
        # Look for numbers after limit keywords
        for keyword in self.limit_keywords:
            if keyword in query:
                pattern = rf"{keyword}\s+(\d+)"
                match = re.search(pattern, query)
                if match:
                    return f"LIMIT {match.group(1)}"
        return ""
    
    def _detect_table_relationships(self, table_info: Dict[str, List[str]]) -> Dict[str, List[Tuple[str, str, str]]]:
        """
        Detect relationships between tables based on intelligent column name analysis.
        Returns a dictionary mapping table names to list of (related_table, from_column, to_column) tuples.
        """
        relationships = {}
        common_id_suffixes = ['id', 'code', 'key', 'no', 'number']
        skip_columns = {'id', 'name', 'description', 'created_at', 'updated_at', 'status', 'type'}
        
        for table1, columns1 in table_info.items():
            relationships[table1] = []
            table1_base = table1.rstrip('s').lower()
            
            for table2, columns2 in table_info.items():
                if table1 != table2:
                    table2_base = table2.rstrip('s').lower()
                    
                    # Look for foreign key patterns in both directions
                    for col1 in columns1:
                        col1_lower = col1.lower()
                        
                        # Skip common non-relationship columns
                        if col1_lower in skip_columns:
                            continue
                        
                        # Pattern 1: Reference by ID/Code (e.g., country_id, customer_code)
                        for suffix in common_id_suffixes:
                            if col1_lower == f"{table2_base}_{suffix}":
                                relationships[table1].append((table2, col1, suffix))
                                break
                        
                        # Pattern 2: Composite references (e.g., country_region_code)
                        for col2 in columns2:
                            col2_lower = col2.lower()
                            if (f"{table2_base}_{col2_lower}" == col1_lower or 
                                f"{col2_lower}_{table2_base}" == col1_lower):
                                relationships[table1].append((table2, col1, col2))
                        
                        # Pattern 3: Shared meaningful columns (excluding common columns)
                        if col1_lower in [c.lower() for c in columns2]:
                            # Only consider if the column name contains table context
                            if (table1_base in col1_lower or table2_base in col1_lower) and \
                               col1_lower not in skip_columns:
                                matching_col = next(c for c in columns2 if c.lower() == col1_lower)
                                relationships[table1].append((table2, col1, matching_col))
                        
                        # Pattern 4: Smart prefix matching
                        col_parts = col1_lower.split('_')
                        if len(col_parts) > 1:
                            prefix = col_parts[0]
                            if prefix == table2_base:
                                # Look for corresponding column in table2
                                suffix = '_'.join(col_parts[1:])
                                matching_cols = [c for c in columns2 if c.lower().endswith(suffix)]
                                if matching_cols:
                                    relationships[table1].append((table2, col1, matching_cols[0]))
        
        # Post-process to remove redundant relationships
        for table in relationships:
            unique_rels = list({(t, f, to) for t, f, to in relationships[table]})
            relationships[table] = unique_rels
        
        return relationships

    def _find_matching_column(self, word: str, columns: List[str]) -> Optional[str]:
        """Find matching column name with better fuzzy matching"""
        word = word.lower()
        
        # Exact match first
        for col in columns:
            if word == col.lower():
                return col
        
        # Check if word is contained in column name
        for col in columns:
            if word in col.lower():
                return col
        
        # Check if column name is contained in word
        for col in columns:
            if col.lower() in word:
                return col
        
        # Check common variations
        word_variations = [
            word.replace('_', ''),
            word.replace(' ', ''),
            word.replace('-', ''),
        ]
        
        for col in columns:
            col_variations = [
                col.lower().replace('_', ''),
                col.lower().replace(' ', ''),
                col.lower().replace('-', ''),
            ]
            
            for word_var in word_variations:
                for col_var in col_variations:
                    if word_var == col_var or word_var in col_var or col_var in word_var:
                        return col
        
        return None

class DatabaseConnection:
    """MySQL Database Connection Manager"""
    
    def __init__(self, host: str, user: str, password: str, database: str):
        self.host = host
        self.user = user
        self.password = password
        self.database = database
        self.connection = None
    
    def connect(self) -> bool:
        """Establish database connection"""
        try:
            self.connection = mysql.connector.connect(
                host=self.host,
                user=self.user,
                password=self.password,
                database=self.database
            )
            return True
        except mysql.connector.Error as err:
            st.error(f"Database connection error: {err}")
            return False
    
    def disconnect(self):
        """Close database connection"""
        if self.connection and self.connection.is_connected():
            self.connection.close()
    
    def get_table_info(self) -> Dict[str, List[str]]:
        """Get table names and their columns"""
        if not self.connection or not self.connection.is_connected():
            return {}
        
        table_info = {}
        cursor = self.connection.cursor()
        
        try:
            # Get all tables
            cursor.execute("SHOW TABLES")
            tables = [table[0] for table in cursor.fetchall()]
            
            # Get columns for each table
            for table in tables:
                cursor.execute(f"DESCRIBE {table}")
                columns = [column[0] for column in cursor.fetchall()]
                table_info[table] = columns
            
        except mysql.connector.Error as err:
            st.error(f"Error fetching table info: {err}")
        finally:
            cursor.close()
        
        return table_info
    
    def execute_query(self, query: str) -> pd.DataFrame:
        """Execute SQL query and return results as DataFrame"""
        if not self.connection or not self.connection.is_connected():
            return pd.DataFrame()
        
        try:
            cursor = self.connection.cursor()
            cursor.execute(query)
            
            # Fetch results
            results = cursor.fetchall()
            columns = [desc[0] for desc in cursor.description]
            
            cursor.close()
            
            return pd.DataFrame(results, columns=columns)
        
        except mysql.connector.Error as err:
            st.error(f"Query execution error: {err}")
            return pd.DataFrame()

def main():
    """Main Streamlit application"""
    st.set_page_config(page_title="Natural Language MySQL Query", page_icon="🔍", layout="wide")
    
    st.title("🔍 Natural Language MySQL Query Tool")
    st.markdown("Ask questions about your database in plain English!")
    
    # Sidebar for database configuration
    with st.sidebar:
        st.header("📊 Database Configuration")
        
        host = st.text_input("Host", value="localhost", help="Database host address")
        user = st.text_input("Username", value="root", help="Database username")
        password = st.text_input("Password", type="password", help="Database password")
        database = st.text_input("Database Name", help="Name of the database to query")
        
        connect_button = st.button("Connect to Database", type="primary")
    
    # Initialize session state
    if 'db_connection' not in st.session_state:
        st.session_state.db_connection = None
    if 'table_info' not in st.session_state:
        st.session_state.table_info = {}
    if 'nl_processor' not in st.session_state:
        st.session_state.nl_processor = NLQueryProcessor()
    
    # Handle database connection
    if connect_button and all([host, user, database]):
        with st.spinner("Connecting to database..."):
            db_conn = DatabaseConnection(host, user, password, database)
            if db_conn.connect():
                st.session_state.db_connection = db_conn
                st.session_state.table_info = db_conn.get_table_info()
                st.sidebar.success("✅ Connected successfully!")
                
                # Display table information
                if st.session_state.table_info:
                    st.sidebar.subheader("Available Tables:")
                    for table, columns in st.session_state.table_info.items():
                        with st.sidebar.expander(f"📋 {table}"):
                            st.write("**Columns:**")
                            for col in columns:
                                st.write(f"• {col}")
            else:
                st.sidebar.error("❌ Connection failed!")
    
    # Main query interface
    if st.session_state.db_connection and st.session_state.table_info:
        st.success("🟢 Database connected! You can now ask questions.")
        
        # Query examples
        with st.expander("💡 Example Queries"):
            st.write("""
            **Selection Queries:**
            - "Show all users"
            - "Get all country names"
            - "Find products with name and price"
            - "List customer emails"
            
            **Filtering Queries:**
            - "Show countries with population greater than 1000000"
            - "Find users with age less than 30"
            - "Get products with price between 10 and 100"
            - "Show customers with name like 'John'"
            
            **Count Queries:**
            - "Count all users"
            - "How many countries are there"
            - "Number of products with price greater than 50"
            - "Total number of customers"
            
            
            **Sorting & Limiting:**
            - "Show users ordered by age"
            - "Get top 5 products by price"
            - "List first 10 customers"
            
            **Multi-table/Complex Queries:**
            - "Show cities and country codes" (selects from city table)
            - "Get countries with their languages" (would need JOIN)
            - "Find users with their order details" (would need JOIN)
            
            **Note:** Simple queries stay within one table when possible!
            """)
        
        # Natural language input
        st.subheader("🗣️ Ask Your Question")
        user_query = st.text_input(
            "What would you like to know?",
            placeholder="e.g., Show all customers with age greater than 30",
            help="Ask your question in plain English"
        )
        
        col1, col2 = st.columns([1, 4])
        with col1:
            query_button = st.button("🔍 Query Database", type="primary")
        with col2:
            if st.button("🔄 Show Raw SQL"):
                if user_query:
                    sql_query = st.session_state.nl_processor.parse_natural_language(
                        user_query, st.session_state.table_info
                    )
                    st.code(sql_query, language="sql")
        
        # Execute query
        if query_button and user_query:
            with st.spinner("Processing your query..."):
                # Convert natural language to SQL
                sql_query = st.session_state.nl_processor.parse_natural_language(
                    user_query, st.session_state.table_info
                )
                
                # Display generated SQL
                st.subheader("🔧 Generated SQL Query")
                st.code(sql_query, language="sql")
                
                # Execute query and display results
                results_df = st.session_state.db_connection.execute_query(sql_query)
                
                if not results_df.empty:
                    st.subheader("📊 Query Results")
                    st.dataframe(results_df, width="stretch")
                    
                    # Display summary
                    st.info(f"Found {len(results_df)} result(s)")
                    
                    # Download option
                    csv = results_df.to_csv(index=False)
                    st.download_button(
                        label="💾 Download Results as CSV",
                        data=csv,
                        file_name="query_results.csv",
                        mime="text/csv"
                    )
                else:
                    st.warning("No results found for your query.")
    
    else:
        st.info("👈 Please configure and connect to your database using the sidebar.")
        
        # Sample configuration help
        st.subheader("🚀 Getting Started")
        st.markdown("""
        1. **Configure Database Connection**: Enter your MySQL database credentials in the sidebar
        2. **Connect**: Click "Connect to Database" to establish connection  
        3. **Query**: Ask questions in natural language once connected
        
        **Sample Database Setup** (for testing):
        ```sql
        -- Create a sample database
        CREATE DATABASE sample_db;
        USE sample_db;
        
        -- Create sample tables
        CREATE TABLE users (
            id INT PRIMARY KEY,
            name VARCHAR(100),
            email VARCHAR(100),
            age INT
        );
        
        CREATE TABLE products (
            id INT PRIMARY KEY,
            name VARCHAR(100),
            price DECIMAL(10,2),
            category VARCHAR(50)
        );
        ```
        """)

if __name__ == "__main__":
    main()
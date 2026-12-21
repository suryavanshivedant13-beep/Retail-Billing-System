## 🗄️ Database Schema

The Retail Billing System uses PostgreSQL to store and manage user information, product details, transactions, and billing records.

 1. Users Table

| Field Name | Data Type | Description |
|---|---|---|
| id | Integer (PK) | Unique User ID |
| username | VARCHAR | Username for Login |
| password | VARCHAR | User Password |
| fullname | VARCHAR | Full Name of User |

### 2. Products Table

| Field Name | Data Type | Description |
|---|---|---|
| id | Integer (PK) | Unique Product ID |
| pname | VARCHAR | Product Name |
| category | VARCHAR | Product Category |
| barcode | VARCHAR | Unique Product Barcode |
| cost_price | NUMERIC | Cost Price of Product |
| selling_price | NUMERIC | Selling Price of Product |
| stock_qty | INTEGER | Available Stock Quantity |

### 3. Transactions Table

| Field Name | Data Type | Description |
|---|---|---|
| id | Integer (PK) | Unique Transaction ID |
| product_id | Integer (FK) | Reference to Product ID |
| qty_sold | INTEGER | Quantity Sold |
| total_amount | NUMERIC | Total Amount After Discount |
| discount | NUMERIC | Discount Applied |
| sale_date | DATE | Date of Transaction |

### 4. Bills Table

| Field Name | Data Type | Description |
|---|---|---|
| id | Integer (PK) | Unique Bill ID |
| total_amount | NUMERIC | Total Bill Amount |
| created_at | DATE | Bill Creation Date |

### Database Technologies

- Database: PostgreSQL
- Primary Key (PK): Uniquely identifies each record.
- Foreign Key (FK): Establishes a relationship between tables.
- Data Storage: Users, Products, Transactions, and Bills.

### Database Benefits

- Structured Data Management
- Efficient Data Storage
- Easy Data Retrieval
- Accurate Transaction Records
- Better Inventory Management

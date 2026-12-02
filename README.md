# Pharmacy Management System

A full-stack Pharmacy Management System designed to simplify pharmacy operations, manage medicine inventory, track purchases and sales, and maintain supplier and stock information.

## Live Demo

**Live Application:** https://pharmacy-management-system-kvbe.onrender.com

**GitHub Repository:** https://github.com/tenali28/Pharmacy-Management-System

## Project Overview

The Pharmacy Management System provides an integrated platform for managing day-to-day pharmacy activities. It helps administrators maintain medicine records, monitor available stock, manage suppliers, record purchases and sales, and track inventory efficiently.

## Features

- **Admin Login:** Secure administrator authentication.
- **Dashboard:** Overview of pharmacy operations and important records.
- **Category Management:** Organize medicines into different categories.
- **Medicine Management:** Add, view, update, and delete medicine details.
- **Supplier Management:** Maintain supplier information.
- **Purchase Management:** Record medicine purchases and supplier transactions.
- **Sales Management:** Record customer sales and calculate transaction amounts.
- **Inventory Management:** Track available medicine quantities.
- **Expiry Validation:** Prevent the sale of expired medicines.
- **Automatic Stock Updates:** Update inventory quantities after successful sales.
- **Database Integration:** Maintain pharmacy information using a relational database.

## Technology Stack

| Component | Technology |
|---|---|
| Frontend | HTML, CSS |
| Backend | Python, Flask |
| Database | MySQL |
| Database Connectivity | PyMySQL |
| Application Server | Gunicorn |
| Deployment | Render |
| Database Hosting | Enzonic |

## Database Design

The project uses a relational MySQL database with the following tables:

1. Category
2. Medicine
3. Supplier
4. Purchase
5. PurchaseItem
6. Sale
7. SaleItem
8. AdminUser

Additional database objects include:

- PharmacyInventory View
- SearchMedicine Stored Procedure
- ValidateSaleItem Trigger
- ReduceStockAfterSale Trigger

## Business Logic

- Medicine quantities are maintained through purchase and sales transactions.
- Expired medicines cannot be sold.
- Sales are validated against available stock.
- Stock quantities are automatically reduced after successful sales.
- Medicine and supplier information can be maintained through administrative operations.

## Running the Project Locally

### 1. Clone the repository

```bash
git clone https://github.com/tenali28/Pharmacy-Management-System.git
cd Pharmacy-Management-System
```

### 2. Create a virtual environment

```bash
python -m venv .venv
```

Activate it on Windows:

```bash
.venv\Scripts\activate
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

### 4. Configure environment variables

Configure the following database settings in your local environment:

```text
DB_HOST=localhost
DB_PORT=3306
DB_NAME=pharmacy_db
DB_USER=root
DB_PASSWORD=your_database_password
FLASK_SECRET_KEY=your_secret_key
```

Use your own MySQL database credentials.

### 5. Run the application

```bash
python app.py
```

Open the application in your browser at:

```text
http://127.0.0.1:5000
```

## Deployment

The application is deployed using Render, with a cloud-hosted MySQL database.

Production configuration and database credentials are maintained through environment variables rather than being hardcoded into the source code.

## Future Enhancements

- Role-based access control
- Improved reporting and analytics
- Low-stock notifications
- Enhanced sales reports
- Additional inventory management features

## Author

Developed as a full-stack academic project to demonstrate practical implementation of Python, Flask, MySQL, database management, and web application deployment.

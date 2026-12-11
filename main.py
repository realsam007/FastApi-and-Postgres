# PART 1 : Load DATABASE_URL from the .env file
import os
from dotenv import load_dotenv
from sqlalchemy import create_engine, text, Column, String, Integer


load_dotenv()
DATABASE_URL=os.getenv("DATABASE_URL")

# PART 2 : Create the Engine (Connection to PostgreSQL)
engine = create_engine(DATABASE_URL)
with engine.connect() as conn:
    version = conn.execute(text("SELECT version()")).scalar()
    print(f"Connected to {version.split(",")[0]}")
    
    
# PART 3 : Create SessionLocal and Base
from sqlalchemy.orm import DeclarativeBase, sessionmaker
SessionLocal=sessionmaker(bind=engine)
db=SessionLocal()

class Base(DeclarativeBase):
    pass


# PART 4 : Create the StudentDB Table

class StudentDB(Base):
    __tablename__="student_records"
    id=Column(String,primary_key=True)
    name=Column(String(50),nullable=False)
    age=Column(Integer,nullable=False)
    course=Column(String(50),nullable=False)
    marks=Column(Integer,nullable=False)
    email=Column(String,nullable=False)

#bind=engine -> every session travels to this road
Base.metadata.create_all(bind=engine)
print("Table ready...")

# PART 5 : Pydantic Schemas for input (StudentCreate,StudentUpdate)
from pydantic import BaseModel,EmailStr,Field,field_validator,computed_field,ConfigDict
from fastapi import HTTPException,Response

class StudentCreate(BaseModel): #Pydantic Model 
    id:str=Field(...,examples=["S001"])
    name:str=Field(...,min_length=2,max_length=50)
    age:int=Field(...,gt=0,le=100)
    email:EmailStr
    course:str=Field(...,max_length=50)
    marks:int=Field(...,ge=0,le=100)
    
    @field_validator("name")
    @classmethod
    def check_name(cls,value):
        if not value.replace(' ','').isalpha():
            raise ValueError("Name must contain letters and spaces Only")
        
        return value.title()
        
class StudentUpdate(BaseModel):
    name:str|None=Field(None,min_length=2,max_length=50)
    age:int|None=Field(None,gt=0,le=100)
    course:str|None=Field(None,max_length=50)
    marks:int|None=Field(None,ge=0,le=100)
    email:EmailStr|None=None
    
    @field_validator("name")
    @classmethod
    def check_name(cls,value):
        if not value.replace(' ','').isalpha():
            raise ValueError("Name must contain letters and spaces Only")
        
        return value.title()
    
    
# PART 6 : Pydantic schemas for Output (StudentResponse, StudentPage,Message)
# from_attributes=True lets pydantic read student.marks (an Object), not only student["marks"]
class StudentResponse(StudentCreate):
    model_config=ConfigDict(from_attributes=True)
    @computed_field
    @property
    def grade(self)->str:
        if self.marks>=90:
            return "A+"
        elif self.marks>=80:
            return "A"
        elif self.marks>=70:
            return "B"
        elif self.marks>=60:
            return "C"
        else:
            return "F"

# PART 7 : get_db() - one session per request
# Opens a session, gives it to the endpoint, always closes it, replaces ,get_data/save_data

#Opens a session, pauses at yield while the Endpoint does its work 
# and once the endpoint completed , it's work , the session will be closed 
def get_db():
    db=SessionLocal()
    try:
        yield db
    
    finally:
        db.close()
# Part 8 : Create the FastAPI app
from fastapi import FastAPI, Path,Depends, Query
from sqlalchemy.orm import Session
from fastapi.middleware.cors import CORSMiddleware
app=FastAPI()
app.add_middleware(CORSMiddleware,allow_origins=["*"],allow_methods=["*"],allow_headers=["*"])
# Part 9 : GET one Student 
@app.get("/student/{student_id}",response_model=StudentResponse,tags=["GET Route"])
def get_student(
                student_id:str=Path(...,description="The ID Of the Student"),
                db:Session=Depends(get_db)
                ):
    student=db.get(StudentDB,student_id)# SELECT .... WHERE ID="S001"
    if student is None:
        raise HTTPException(status_code=404,detail=f"Student with the ID : {student_id} Not found")
    return student
    

# Part 10 : Post Create a Student 
from sqlalchemy.exc import IntegrityError
@app.post("/CreateStudent",response_model=StudentResponse,status_code=201,tags=["Post Route"])
def create_student(student:StudentCreate,
                   db:Session=Depends(get_db)):
    if db.get(StudentDB,student.id):
        raise HTTPException(status_code=400,detail=f"Stuydent with the ID: {student.id} already Exists") 
    
    new_student=StudentDB(**student.model_dump())
    db.add(new_student)
    try: 
        db.commit()
    except IntegrityError:
        db.rollback()    # Cancels Everything the session did since the last commit
        raise HTTPException(status_code=400,detail=f"Email '{student.email}' is already used by another Student ")
    db.refresh(new_student)
    return new_student


# Part 11 : PUT - Update a Student 

@app.put('/UpdateStudent/{student_id}',tags=["PUT Route"])
def update_student(
    student_data: StudentUpdate,
    student_id: str = Path(..., description="The ID of the Student"),
    db: Session = Depends(get_db)
):
    db_student = db.get(StudentDB, student_id)

    if db_student is None:
        raise HTTPException(
            status_code=404,
            detail=f"Student with ID: {student_id} does not exist."
        )

    changes = student_data.model_dump(exclude_unset=True)

    for key, val in changes.items():
        setattr(db_student, key, val)

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=400,
            detail=f"Email '{student_data.email}' is already used by another student."
        )

    db.refresh(db_student)

    return db_student

# Part 12: DELETE - Remove a Student 
@app.delete("/DeleteStudent/{student_id}",tags=["Delete Route"])
def DeleteStudent(student_id: str = Path(..., description="The ID of the Student"),
                  db:Session=Depends(get_db)):
    student=db.get(StudentDB,student_id)
    if student is None:
        raise HTTPException(status_code=404,detail=f"Student with ID {student_id} Not found")
    
    db.delete(student)
    db.commit()
    return {"message" :f"Student with id : '{student_id}' is Deleted Successfully "}

# Part 13: Get All students (filter + sort + paginate)
from sqlalchemy import func
SORT_FIELDS = ["marks","age","name"]
SORT_ORDER = ["asc","desc"]

@app.get('/students',tags=["GET Route"])
def get_all(
    course: str = Query(None, description="show only students in this course",
                        examples=["Python"]),
    sort_by: str |None=Query(None,description="Sort by marks,name, age"),
    order:str = Query(None, description="asc or desc", examples=["asc","desc"]),
    page:int = Query(1,description="Which Page You Want (Start from 1)"),
    limit: int = Query(2,description="Enter number of Records on Each Page(1 to 100)",le=100),
    db:Session = Depends(get_db)
):
    if sort_by is None and sort_by not in SORT_FIELDS:
        raise HTTPException(status_code=400, detail=f"Invalid sort_by '{sort_by}, Choose from {SORT_FIELDS}'")
    
    if order not in SORT_ORDER:
        raise HTTPException(status_code=400,detail=f"Invalid order '{order},choose from {SORT_ORDER}'")
    
    query =db.query(StudentDB) #SELECT *from student_records 
    if course:              #WHERE -> SELECT *from student_records WHERE course == "Python"
        query=query.filter(func.lower(StudentDB.course) == course.lower())
    
    total_students=query.count()
    
    if sort_by:
        column=getattr(StudentDB,sort_by)  #"marks" -> StudentDB.marks
        
        if order=="desc":
            query =query.order_by(column.desc())
        else:
            query=query.order_by(column.asc())
    
    else:
        query=query.order_by(StudentDB.id)  #Fixed Order, so pages never repeat a Student 
        
    
    start=(page-1)*limit #page=2,limit=2
    students=query.offset(start).limit(limit).all()
        
    return {
        "page":page,
        "limit":limit,
        "total_students":total_students,
        "students":students
    }
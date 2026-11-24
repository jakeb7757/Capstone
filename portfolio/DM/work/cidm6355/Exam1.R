#import training and prediction datasets
Exam1<-read.csv(file.choose(),header=T,stringsAsFactors = T)
Exam1_predict<-read.csv(file.choose(),header=T,stringsAsFactors = T)
#Check the structure of the datasets
str(Exam1)
str(Exam1_predict)
#Select only those records with US in the attribute currency
Exam1_2<-Exam1[Exam1$Currency!='GBP',]
#Check whether GBP records are removed and missing data issues
summary(Exam1_2)
str(Exam1_2)
#Remove the attribute Currency with only one level
Exam1New<-subset(Exam1_2, select=-Currency)
#Check whether the attribute is removed
str(Exam1New)
#Replace the missing data in OpenPrice using the minimal of OpenPrice
Exam1New$OpenPrice[which(is.na(Exam1New$OpenPrice))]<-min(Exam1New$OpenPrice,na.rm=T)
#Check if missing values are replaced
summary(Exam1New)
#install the party package
install.packages("party")
#invoke the necessary package for decision tree
library("party")
#Create the decision tree model
DT<-ctree(Competitive ~., data=Exam1New)
#Apply the model for prediction and store it in R_DT
R_DT<-predict(DT,Exam1_predict)
#Display how many auctions are predicted to attract bids
summary(R_DT)
#invoke the package needed for Naive Bayes
library("e1071")
#Create the Naive Bayes model
NB<-naiveBayes(Competitive ~., data=Exam1New)
#Apply the model for prediction and store it in R_NB
R_NB<-predict(NB,Exam1_predict)
#Display how many auctions are predicted to attract bids
summary(R_NB)
#Create the Logistic Regression model
LR<-glm(Competitive ~., family="binomial", data=Exam1New)
#Apply the model for prediction and store it in R_LRP
R_LRP<-predict(LR,Exam1_predict,type="response")
#Convert probabilities to prediction class and convert it to a factor
R_LR<-as.factor(ifelse(R_LRP > 0.5, "yes", "no"))
#Display how many auctions are predicted to attract bids
summary(R_LR)
#Invoke the package needed for Neural Net
library("nnet")
#set the seed the same as Lab6
set.seed(1000)
#Create the Neural Net model
NN<-nnet(Competitive ~., data=Exam1New, size=8,maxit=10000)
#Apply the model for prediction and store it in R_NNP
R_NNP<-predict(NN,Exam1_predict)
#Convert probabilities to prediction class and then convert it to a factor
R_NN<-as.factor(ifelse(R_NNP > 0.5, "yes", "no"))
#Display how many auctions are predicted to attract bids
summary(R_NN)
#Convert all the predictions to vector and then combine all of them using rbind
R_Predict<-rbind(as.vector(R_DT),as.vector(R_NB),as.vector(R_LR),as.vector(R_NN))
#Transpose the combination and then convert it to a data frame
R_DF<-as.data.frame(t(R_Predict))
#Rename all the columns
colnames(R_DF)<-c("R_DT","R_NB","R_LR","R_NN")
#Write R_DF to a CSV file
write.csv(R_DF,"C:\\Users\\jquie\\Documents\\6355\\R_DF.csv")
